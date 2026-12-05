"""Global two-phase location recognizer and normalizer (pycountry, geonamescache, RapidFuzz).

Purely identifies and normalizes locations (or Remote) without filtering by country;
callers decide which countries to keep or discard.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

import geonamescache
import pycountry
from pydantic import BaseModel
from rapidfuzz import process
from rapidfuzz.distance import DamerauLevenshtein

# GeoNames uses numeric admin1 codes for Canadian provinces/territories.
_CA_GEONAMES_ADMIN1 = {
    "01": "AB",
    "02": "BC",
    "03": "MB",
    "04": "NB",
    "05": "NL",
    "07": "NS",
    "08": "ON",
    "09": "PE",
    "10": "QC",
    "11": "SK",
    "12": "YT",
    "13": "NT",
    "14": "NU",
}

_REMOTE_RE = re.compile(r"\b(?:remote|worldwide|work from home|wfh|anywhere)\b", re.I)
_ALT_SPLIT_RE = re.compile(r"\s*[-/()]\s*")

# Common North American metro areas -> (country_code, region_code, display_name).
AREA_DEFINITIONS: dict[str, tuple[str, str, str]] = {
    "gta": ("CA", "ON", "Greater Toronto Area"),
    "greater toronto area": ("CA", "ON", "Greater Toronto Area"),
    "greater vancouver": ("CA", "BC", "Greater Vancouver"),
    "metro vancouver": ("CA", "BC", "Greater Vancouver"),
    "greater montreal": ("CA", "QC", "Greater Montreal"),
    "bay area": ("US", "CA", "San Francisco Bay Area"),
    "sf bay area": ("US", "CA", "San Francisco Bay Area"),
    "san francisco bay area": ("US", "CA", "San Francisco Bay Area"),
    "silicon valley": ("US", "CA", "Silicon Valley"),
    "nyc metro": ("US", "NY", "New York Metro Area"),
    "tri state area": ("US", "NY", "Tri-State Area"),
    "dmv": ("US", "DC", "Washington Metro Area"),
    "dc metro": ("US", "DC", "Washington Metro Area"),
    "dfw": ("US", "TX", "Dallas-Fort Worth"),
    "greater seattle": ("US", "WA", "Greater Seattle Area"),
    "greater boston": ("US", "MA", "Greater Boston Area"),
    "chicagoland": ("US", "IL", "Greater Chicago Area"),
    "research triangle": ("US", "NC", "Research Triangle"),
}


def _strip_accents(value: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", value) if not unicodedata.combining(ch)
    )


def _norm_key(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", _strip_accents(value)).casefold()
    text = text.replace("&", " and ")
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


@dataclass(frozen=True, slots=True)
class _Candidate:
    kind: Literal["country", "region", "city"]
    country_code: str
    region_code: str | None = None
    name: str = ""
    population: int = 0
    fuzzy: bool = False
    is_alias: bool = False


def _load_country_index() -> tuple[dict[str, str], dict[str, str]]:
    names: dict[str, str] = {}
    aliases: dict[str, str] = {"uk": "GB"}
    for country in pycountry.countries:
        code = country.alpha_2
        clean = _strip_accents(getattr(country, "common_name", None) or country.name)
        names[code] = clean
        for raw_alias in (
            code,
            country.alpha_3,
            country.name,
            getattr(country, "common_name", None),
            getattr(country, "official_name", None),
        ):
            if raw_alias:
                aliases[_norm_key(raw_alias)] = code
    return names, aliases


COUNTRY_NAMES, COUNTRY_ALIASES = _load_country_index()


def _load_region_index() -> tuple[dict[tuple[str, str], str], dict[str, list[_Candidate]]]:
    names: dict[tuple[str, str], str] = {}
    by_key: dict[str, list[_Candidate]] = {}

    for sub in pycountry.subdivisions:
        cc = sub.country_code
        rc = sub.code.split("-", 1)[1]
        clean = _strip_accents(sub.name)
        names[(cc, rc)] = clean
        cand = _Candidate("region", cc, rc, clean)
        by_key.setdefault(_norm_key(clean), []).append(cand)
        if cc in {"CA", "US"}:
            by_key.setdefault(rc.casefold(), []).append(cand)

    # Extra common North American region aliases.
    for key, cc, rc in (
        ("newfoundland", "CA", "NL"),
        ("pei", "CA", "PE"),
        ("washington dc", "US", "DC"),
        ("washington d c", "US", "DC"),
        ("district columbia", "US", "DC"),
    ):
        by_key.setdefault(key, []).append(_Candidate("region", cc, rc, names[(cc, rc)]))

    return names, by_key


_REGION_NAMES, _REGIONS_BY_KEY = _load_region_index()
CANADIAN_REGION_NAMES = {rc: name for (cc, rc), name in _REGION_NAMES.items() if cc == "CA"}
US_REGION_NAMES = {rc: name for (cc, rc), name in _REGION_NAMES.items() if cc == "US"}


def _load_city_index() -> dict[str, list[_Candidate]]:
    gc = geonamescache.GeonamesCache()
    index: dict[str, list[_Candidate]] = {}

    for city in gc.get_cities().values():
        country = city["countrycode"]
        if country not in COUNTRY_NAMES:
            continue
        clean_name = _strip_accents(city["name"])
        key = _norm_key(clean_name)
        pop = int(city.get("population") or 0)
        admin1 = city.get("admin1code") or ""
        region: str | None = None
        if country == "CA":
            region = _CA_GEONAMES_ADMIN1.get(admin1)
        elif country == "US" and (country, admin1) in _REGION_NAMES:
            region = admin1

        primary = _Candidate("city", country, region, clean_name, population=pop)
        index.setdefault(key, []).append(primary)
        alt_keys: set[str] = set()
        for alt in city.get("alternatenames") or ():
            alt_clean = _strip_accents(alt)
            if alt_clean.isascii():
                alt_key = _norm_key(alt_clean)
                if len(alt_key) >= 2 and alt_key != key:
                    alt_keys.add(alt_key)
        if alt_keys:
            alias_cand = _Candidate(
                "city", country, region, clean_name, population=pop, is_alias=True
            )
            for k in alt_keys:
                index.setdefault(k, []).append(alias_cand)

    # Fold common metro areas directly into the city index.
    for key, (cc, rc, display) in AREA_DEFINITIONS.items():
        index.setdefault(key, []).append(_Candidate("city", cc, rc, display, population=1_000_000))

    for items in index.values():
        items.sort(key=lambda c: (not c.is_alias, c.population), reverse=True)
    return index


_CITIES_BY_KEY = _load_city_index()

_FUZZY_REGION_COUNTRY_VOCAB: list[str] = sorted(
    {
        *(k for k in COUNTRY_ALIASES if len(k) >= 5),
        *(k for k in _REGIONS_BY_KEY if len(k) >= 5),
        *(k for k in AREA_DEFINITIONS if len(k) >= 5),
    }
)
_FUZZY_CITY_VOCAB: list[str] = sorted(
    {
        key
        for key, items in _CITIES_BY_KEY.items()
        if len(key) >= 5 and any(c.population >= 100_000 for c in items)
    }
)


class Location(BaseModel):
    city: str | None = None
    region_code: str | None = None
    country_code: str | None = None
    normalized: str = ""


def _exact_candidates(key: str) -> list[_Candidate]:
    if not key:
        return []
    found: list[_Candidate] = []
    if key in COUNTRY_ALIASES:
        cc = COUNTRY_ALIASES[key]
        found.append(_Candidate("country", cc, name=COUNTRY_NAMES[cc]))
    if key in _REGIONS_BY_KEY:
        found.extend(_REGIONS_BY_KEY[key])
    if key in _CITIES_BY_KEY:
        found.extend(_CITIES_BY_KEY[key])
    return found


def _fuzzy_candidates(key: str) -> list[_Candidate]:
    """RapidFuzz fallback; only runs when exact lookup returned nothing."""
    if len(key) < 5:
        return []

    match = process.extractOne(
        key,
        _FUZZY_REGION_COUNTRY_VOCAB,
        scorer=DamerauLevenshtein.normalized_similarity,
        score_cutoff=0.82,
    )
    if match is not None and DamerauLevenshtein.distance(key, match[0]) <= 2:
        return [
            _Candidate(c.kind, c.country_code, c.region_code, c.name, c.population, fuzzy=True)
            for c in _exact_candidates(match[0])
        ]

    city_match = process.extractOne(
        key,
        _FUZZY_CITY_VOCAB,
        scorer=DamerauLevenshtein.normalized_similarity,
        score_cutoff=0.84,
    )
    max_dist = 1 if len(key) <= 7 else 2
    if city_match is not None and DamerauLevenshtein.distance(key, city_match[0]) <= max_dist:
        return [
            _Candidate(c.kind, c.country_code, c.region_code, c.name, c.population, fuzzy=True)
            for c in _exact_candidates(city_match[0])
            if c.kind == "city"
        ]
    return []


def _candidates_for_token(token: str) -> list[_Candidate]:
    key = _norm_key(token)
    return _exact_candidates(key) or _fuzzy_candidates(key)


def _is_compatible(cand: _Candidate, country: str, region: str | None) -> bool:
    if cand.country_code != country:
        return False
    if cand.kind == "country":
        return True
    if region is not None:
        return cand.region_code is None or cand.region_code == region
    return cand.kind == "city"


def _resolve_tokens(
    parts: list[str],
    known_country: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Resolve (city, region_code, country_code) globally across all tokens."""
    token_cands = [_candidates_for_token(part) for part in parts]
    anchor_country = COUNTRY_ALIASES.get(_norm_key(known_country)) if known_country else None

    hypotheses: set[tuple[str, str | None]] = set()
    for cands in token_cands:
        for c in cands:
            hypotheses.add((c.country_code, c.region_code))
            if c.region_code is not None:
                hypotheses.add((c.country_code, None))

    if not hypotheses:
        return _strip_accents(parts[0]), None, anchor_country

    def score(hyp: tuple[str, str | None]) -> tuple[int, int, int, int, int, int, int, int]:
        h_country, h_region = hyp
        matched = exact = primary = anchors = explicit_region_hits = max_pop = 0
        for cands in token_cands:
            compat = [c for c in cands if _is_compatible(c, h_country, h_region)]
            if not compat:
                continue
            matched += 1
            if any(not c.fuzzy for c in compat):
                exact += 1
            if any(not c.fuzzy and not c.is_alias for c in compat):
                primary += 1
            if len({c.country_code for c in cands}) == 1:
                anchors += 1
            if h_region is not None and any(
                c.kind == "region" and c.region_code == h_region for c in compat
            ):
                explicit_region_hits += 1
            pop_pool = [c for c in compat if not c.is_alias] or compat
            max_pop = max(max_pop, *(c.population for c in pop_pool))
        anchor_match = 1 if (anchor_country and h_country == anchor_country) else 0
        has_region = 1 if h_region is not None else 0
        return (
            matched,
            exact,
            primary,
            anchors,
            anchor_match,
            explicit_region_hits,
            max_pop,
            has_region,
        )

    best_country, best_region = max(hypotheses, key=score)

    city: str | None = None
    unmatched: list[str] = []
    for idx, (part, cands) in enumerate(zip(parts, token_cands, strict=True)):
        compat = [c for c in cands if _is_compatible(c, best_country, best_region)]
        if not compat:
            unmatched.append(_strip_accents(part))
            continue
        cities = [c for c in compat if c.kind == "city"]
        region_or_country = [c for c in compat if c.kind in {"region", "country"}]
        if cities and not region_or_country:
            city = city or cities[0].name
        elif cities and region_or_country and city is None:
            # Prefer city role only when another token already supplies the region.
            other_has_region = any(
                c.kind == "region"
                and c.country_code == best_country
                and c.region_code == best_region
                for other_idx, other_cands in enumerate(token_cands)
                if other_idx != idx
                for c in other_cands
            )
            if other_has_region:
                city = cities[0].name

    if city is None and unmatched:
        city = unmatched[0]
    return city, best_region, best_country


def parse_location(value: str | None, *, known_country: str | None = None) -> Location:
    if not value:
        return Location()
    raw = value.strip()

    if _REMOTE_RE.search(raw):
        return Location(normalized="remote")

    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if len(parts) == 1 and not _exact_candidates(_norm_key(parts[0])):
        alt_parts = [part.strip() for part in _ALT_SPLIT_RE.split(parts[0]) if part.strip()]
        if len(alt_parts) > 1:
            parts = alt_parts
    if not parts:
        return Location()

    city, region, country = _resolve_tokens(parts, known_country=known_country)
    normalized_parts = [_norm_key(item) for item in (city, region, country) if item]
    return Location(
        city=city,
        region_code=region,
        country_code=country,
        normalized="|".join(normalized_parts),
    )


def format_location_display(location: Location, fallback: str | None = None) -> str | None:
    """Format an already-parsed Location into one user-facing display string."""
    if location.normalized == "remote":
        return "Remote"
    if location.country_code or location.region_code:
        region_name = (
            _REGION_NAMES.get((location.country_code, location.region_code))
            if (location.country_code and location.region_code)
            else None
        )
        country_name = COUNTRY_NAMES.get(location.country_code) if location.country_code else None
        parts = [
            location.city,
            region_name or location.region_code,
            country_name or location.country_code,
        ]
        return ", ".join(part for part in parts if part) or fallback
    return fallback or location.city


def clean_location_display(value: str | None, *, known_country: str | None = None) -> str | None:
    """Return one user-facing spelling for a raw job location."""
    if not value or not value.strip():
        return None
    raw = value.strip()
    return format_location_display(parse_location(raw, known_country=known_country), fallback=raw)


def normalize_region_code(value: str | None, country_code: str | None) -> str | None:
    if not value:
        return None
    key = _norm_key(value)
    cands = _REGIONS_BY_KEY.get(key) or []
    if country_code:
        for cand in cands:
            if cand.country_code == country_code and cand.region_code:
                return cand.region_code
    if cands and cands[0].region_code:
        return cands[0].region_code
    return value.strip().upper()


def expand_region_filter_values(region: str, country: str | None = None) -> list[str]:
    """Return sorted lowercase spellings (raw, code, full name) matching a region filter."""

    country_code = COUNTRY_ALIASES.get((country or "").lower())
    region_code = normalize_region_code(region, country_code)
    values = {region.lower()}
    if region_code:
        values.add(region_code.lower())
        region_name = (
            CANADIAN_REGION_NAMES.get(region_code)
            if country_code == "CA"
            else US_REGION_NAMES.get(region_code)
        )
        if region_name:
            values.add(region_name.lower())
    return sorted(values)


def expand_country_filter_values(country: str) -> list[str]:
    """Return sorted lowercase spellings (aliases, ISO code, full name) matching a country."""

    country_code = COUNTRY_ALIASES.get(country.lower(), country.upper())
    values = {alias for alias, code in COUNTRY_ALIASES.items() if code == country_code}
    values.add(country_code.lower())
    if country_code in COUNTRY_NAMES:
        values.add(COUNTRY_NAMES[country_code].lower())
    return sorted(values)
