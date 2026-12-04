"""Reference data for places, built from maintained datasets.

- Countries come from pycountry (ISO 3166-1); US states and Canadian
  provinces from its ISO 3166-2 data.
- Cities come from GeoNames through geonamescache, down to 15,000 people.
  Smaller towns need no entry: postings write their state ("Tarrytown, NY"),
  and an unknown town keeps the state and country it was written with. The
  1,000-people file would add about 200 MB of memory for no change in scope.
- A short supplement adds metro areas and abbreviations GeoNames lacks.

The city index is built on first use, so importing this module stays cheap.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from functools import cache
from typing import Literal

import geonamescache
import pycountry
from rapidfuzz import process
from rapidfuzz.distance import DamerauLevenshtein

# Countries we collect. Their small towns are indexed and they win ties.
SCOPE_COUNTRIES = frozenset({"US", "CA"})
# A US/Canadian city counts as this many times its population against a
# same-named city elsewhere: "Santa Clara" is California, not Cuba.
_SCOPE_POPULATION_WEIGHT = 3
_MIN_POPULATION = 15_000
# GeoNames alternate names are noisy: airport codes, old names, and names of
# neighbouring towns ("Franklin" for Columbus). Only large cities contribute
# them, and only spellings of the same name ("New York" for New York City).
_ALT_NAME_MIN_POPULATION = 100_000

# GeoNames numbers Canadian provinces; ISO 3166-2 uses letters.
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

# Names a job posting may use for a country besides ISO's own.
_COUNTRY_TEXT_ALIASES = {
    "us": "US",
    "u s": "US",
    "usa": "US",
    "u s a": "US",
    "united states of america": "US",
    "uk": "GB",
    "u k": "GB",
    "great britain": "GB",
    "britain": "GB",
    "england": "GB",
    "scotland": "GB",
    "wales": "GB",
}

# Common short forms of US/Canadian regions that ISO does not list.
_REGION_ALIASES = (
    ("newfoundland", "CA", "NL"),
    ("pei", "CA", "PE"),
    ("washington dc", "US", "DC"),
    ("washington d c", "US", "DC"),
    ("d c", "US", "DC"),
    ("district columbia", "US", "DC"),
    ("washington state", "US", "WA"),
)

# Metro areas -> (country, region, display name).
AREAS: dict[str, tuple[str, str, str]] = {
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

# Abbreviations postings use for cities -> the GeoNames name they stand for.
_CITY_ABBREVIATIONS = {
    "sf": "san francisco",
    "south sf": "south san francisco",
    "nyc": "new york city",
}


def strip_accents(value: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", value) if not unicodedata.combining(ch)
    )


def norm_key(value: str | None) -> str:
    """Lowercase ASCII words: ``"Montréal, QC"`` -> ``"montreal qc"``."""
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", strip_accents(value)).casefold()
    text = text.replace("&", " and ")
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


@dataclass(frozen=True, slots=True)
class Place:
    kind: Literal["country", "region", "city"]
    country_code: str
    region_code: str | None = None
    name: str = ""
    population: int = 0
    alias: bool = False


# --------------------------------------------------------------------------- countries


def _load_countries() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    names: dict[str, str] = {}
    field_aliases: dict[str, str] = {}
    text_aliases: dict[str, str] = dict(_COUNTRY_TEXT_ALIASES)
    for country in pycountry.countries:
        code = country.alpha_2
        names[code] = strip_accents(getattr(country, "common_name", None) or country.name)
        for raw in (
            country.name,
            getattr(country, "common_name", None),
            getattr(country, "official_name", None),
            country.alpha_3,
        ):
            if raw:
                text_aliases.setdefault(norm_key(raw), code)
        # A country field may also hold the two-letter code. Free text may not:
        # "IL" there is Illinois, not Israel.
        field_aliases[code.casefold()] = code
    field_aliases.update(text_aliases)
    return names, field_aliases, text_aliases


COUNTRY_NAMES, COUNTRY_ALIASES, _COUNTRY_TEXT = _load_countries()


def country_from_field(value: str | None) -> str | None:
    """ISO code for a structured country field: ``"CA"``, ``"CAN"``, ``"Canada"``."""
    return COUNTRY_ALIASES.get(norm_key(value)) if value else None


def country_from_text(token: str) -> str | None:
    """ISO code for a country written out in free text; two-letter codes excluded."""
    return _COUNTRY_TEXT.get(norm_key(token))


def alpha2_country(token: str) -> str | None:
    key = norm_key(token)
    return key.upper() if len(key) == 2 and key.upper() in COUNTRY_NAMES else None


# --------------------------------------------------------------------------- regions


def _load_regions() -> tuple[dict[tuple[str, str], str], dict[str, list[Place]]]:
    """US states and Canadian provinces/territories, by name and by code.

    Other countries' subdivisions are not indexed: a foreign posting is out of
    scope whatever its region, and their names ("San Jose" in Costa Rica)
    would only take US cities away.
    """
    names: dict[tuple[str, str], str] = {}
    by_key: dict[str, list[Place]] = {}
    for cc in sorted(SCOPE_COUNTRIES):
        for sub in pycountry.subdivisions.get(country_code=cc):
            rc = sub.code.split("-", 1)[1]
            name = strip_accents(sub.name)
            names[(cc, rc)] = name
            place = Place("region", cc, rc, name)
            by_key.setdefault(norm_key(name), []).append(place)
            by_key.setdefault(rc.casefold(), []).append(place)
    for key, cc, rc in _REGION_ALIASES:
        by_key.setdefault(key, []).append(Place("region", cc, rc, names[(cc, rc)]))
    return names, by_key


REGION_NAMES, _REGIONS_BY_KEY = _load_regions()


def regions(token: str, country: str | None = None) -> list[Place]:
    """US states and Canadian provinces named by ``token``."""
    places = _REGIONS_BY_KEY.get(norm_key(token), [])
    return [p for p in places if p.country_code == country] if country else list(places)


def is_scope_region_code(token: str) -> bool:
    key = norm_key(token)
    return len(key) == 2 and key in _REGIONS_BY_KEY


def is_scope_region_name(token: str) -> bool:
    key = norm_key(token)
    return len(key) > 2 and key in _REGIONS_BY_KEY


@cache
def _fuzzy_vocabulary() -> tuple[str, ...]:
    keys = {key for key in _REGIONS_BY_KEY if len(key) >= 5}
    keys |= {
        key for key, code in _COUNTRY_TEXT.items() if len(key) >= 5 and code in SCOPE_COUNTRIES
    }
    return tuple(sorted(keys))


def fuzzy_region_or_country(token: str) -> Place | None:
    """Correct a misspelt US/Canadian state, province or country name ("Ontraio")."""
    key = norm_key(token)
    if len(key) < 5:
        return None
    match = process.extractOne(
        key,
        _fuzzy_vocabulary(),
        scorer=DamerauLevenshtein.normalized_similarity,
        score_cutoff=0.8,
    )
    if match is None or DamerauLevenshtein.distance(key, match[0]) > (1 if len(key) < 7 else 2):
        return None
    found = regions(match[0])
    if found:
        return found[0]
    code = _COUNTRY_TEXT.get(match[0])
    return Place("country", code, name=COUNTRY_NAMES[code]) if code else None


# --------------------------------------------------------------------------- cities


@cache
def _city_index() -> dict[str, list[Place]]:
    index: dict[str, list[Place]] = {}
    cache_ = geonamescache.GeonamesCache(min_city_population=_MIN_POPULATION)
    for city in cache_.get_cities().values():
        cc = city["countrycode"]
        population = int(city.get("population") or 0)
        if cc not in COUNTRY_NAMES:
            continue
        admin1 = city.get("admin1code") or ""
        region = _CA_GEONAMES_ADMIN1.get(admin1) if cc == "CA" else admin1
        if (cc, region) not in REGION_NAMES:
            region = None
        name = strip_accents(city["name"])
        key = norm_key(name)
        index.setdefault(key, []).append(Place("city", cc, region, name, population))
        if population < _ALT_NAME_MIN_POPULATION:
            continue
        alias = Place("city", cc, region, name, population, alias=True)
        for alt in city.get("alternatenames") or ():
            alt = strip_accents(alt)
            alt_key = norm_key(alt)
            if (
                alt.isascii()
                and not alt.isupper()
                and alt_key
                and alt_key != key
                and alt_key.split()[0] == key.split()[0]
            ):
                index.setdefault(alt_key, []).append(alias)

    for key, (cc, rc, display) in AREAS.items():
        index.setdefault(key, []).append(Place("city", cc, rc, display, 1_000_000))
    for short, target in _CITY_ABBREVIATIONS.items():
        index.setdefault(short, []).extend(
            replace(p, alias=True)
            for p in index.get(target, [])
            if p.country_code in SCOPE_COUNTRIES and not p.alias
        )
    for places in index.values():
        places.sort(key=lambda p: (p.alias, -p.population))
    return index


def cities(token: str, country: str | None = None, region: str | None = None) -> list[Place]:
    """Cities named ``token``, optionally inside a country and region."""
    places = _city_index().get(norm_key(token), [])
    if country:
        places = [p for p in places if p.country_code == country]
    if region:
        places = [p for p in places if p.region_code == region]
    return places


def best_city(places: list[Place], prefer_country: str | None = None) -> Place | None:
    """Pick among same-named cities: the hinted country, then size weighted to US/CA."""
    if not places:
        return None
    if prefer_country:
        preferred = [p for p in places if p.country_code == prefer_country]
        if preferred:
            places = preferred

    def weight(place: Place) -> tuple[bool, int]:
        factor = _SCOPE_POPULATION_WEIGHT if place.country_code in SCOPE_COUNTRIES else 1
        return (not place.alias, place.population * factor)

    return max(places, key=weight)
