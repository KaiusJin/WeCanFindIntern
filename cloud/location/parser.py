"""Turn one place into a ``Location``.

Two entry points:

- ``resolve_location`` for boards that send structured fields (Indeed's
  city/state/country, Ashby's postal address, a provider's ISO country). The
  fields are trusted; text only fills what they leave out.
- ``parse_location`` for free text. Postings write a place as
  ``City, Region, Country`` with the trailing parts optional, so the text is
  read from the right: a country, then a state or province, then a city looked
  up inside them. Only when neither country nor region is written does a bare
  name fall back to the most likely city.

Anything with a remote marker is ``Remote``, with no country.
"""

from __future__ import annotations

from collections.abc import Sequence

from . import gazetteer as gz
from .model import Location, remote_location
from .text import clean, is_remote, metro_core, parts


def parse_location(value: str | None, *, known_country: str | None = None) -> Location:
    """Read one place written as text.

    ``known_country`` is the country the source was searched in. It only
    settles a bare, ambiguous name ("London" on a Canadian search); a country
    written in the text always wins.
    """
    if not value or not value.strip():
        return Location()
    if is_remote(value):
        return remote_location()
    hint = gz.country_from_field(known_country)
    cleaned = clean(value)
    tokens = parts(cleaned)
    if not tokens:
        return Location()
    location = _resolve(tokens, hint)
    if location.country_code is None and len(tokens) == 1 and "-" in cleaned:
        # "Kitchener-Waterloo": a hyphenated pair of places.
        hyphenated = [part.strip() for part in cleaned.split("-") if part.strip()]
        retry = _resolve(hyphenated, hint)
        if retry.country_code is not None:
            return retry
    return location


def resolve_location(
    *,
    city: str | None = None,
    region: str | None = None,
    country: str | None = None,
    text: str | None = None,
) -> Location:
    """Build a ``Location`` from a board's structured address fields.

    ``country`` may be an ISO code or a name; ``region`` a code or a name.
    ``text`` is the board's display string, used only for parts the fields
    leave out.
    """
    if is_remote(city) or (is_remote(text) and not (city or region)):
        return remote_location()
    country_code = gz.country_from_field(country)
    region_code = None
    if region:
        places = gz.regions(region, country_code) if country_code else gz.regions(region)
        if places:
            region_code = places[0].region_code
            country_code = country_code or places[0].country_code
    if country_code is None:
        written = ", ".join(part for part in (city, region, country) if part)
        return parse_location(written or text)
    if city and city.strip():
        place = _city_within([city], country_code, region_code)
        if place is None:
            return _location(gz.strip_accents(clean(city)), region_code, country_code)
        return _location(place.name, region_code or _scope_region(place), country_code)
    if text:
        parsed = parse_location(text, known_country=country_code)
        if parsed.country_code == country_code and region_code in (None, parsed.region_code):
            return _location(parsed.city, parsed.region_code, country_code)
    return _location(None, region_code, country_code)


# --------------------------------------------------------------------------- text reading


def _resolve(tokens: list[str], hint: str | None) -> Location:
    tokens = _country_last(tokens)
    written_country, tokens = _take_country(tokens)
    region, country, tokens, region_token = _take_region(tokens, written_country)
    if not tokens:
        return _location(None, region, country)

    if country is None:
        place = _city_anywhere(tokens, hint)
        if place is None:
            return _location(gz.strip_accents(tokens[0]), None, hint)
        return _location(place.name, _scope_region(place), place.country_code)

    place = _city_within(tokens, country, region)
    if place is None and written_country is None and region_token is not None:
        # "Toronto, CA": a two-letter code that is a US state and also a
        # country. Read it as the country when only that makes the city fit.
        other = gz.alpha2_country(region_token)
        if other and other != country:
            place = _city_within(tokens, other, None)
            if place is not None:
                country, region = other, None
    if place is None:
        return _location(gz.strip_accents(tokens[-1]), region, country)
    return _location(place.name, region or _scope_region(place), country)


def _country_last(tokens: list[str]) -> list[str]:
    """Reverse ``US, CA, Santa Clara`` so the country comes last."""
    if len(tokens) < 2:
        return tokens
    first, last = tokens[0], tokens[-1]
    first_is_country = gz.country_from_text(first) and not gz.is_scope_region_name(first)
    last_is_place_part = (
        gz.country_from_text(last) or gz.regions_in_text(last) or gz.alpha2_country(last)
    )
    return list(reversed(tokens)) if first_is_country and not last_is_place_part else tokens


def _take_country(tokens: list[str]) -> tuple[str | None, list[str]]:
    last = tokens[-1]
    # "Georgia" in a North American posting is the state.
    code = None if gz.is_scope_region_name(last) else gz.country_from_text(last)
    if code is None and len(tokens) >= 2:
        # A two-letter code is a country only after one of its own regions
        # ("Toronto, ON, CA") or when no US state/province uses it ("Paris, FR").
        iso = gz.alpha2_country(last)
        if iso and (gz.regions(tokens[-2], iso) or not gz.is_scope_region_code(last)):
            code = iso
    return (code, tokens[:-1]) if code else (None, tokens)


def _take_region(
    tokens: list[str], country: str | None
) -> tuple[str | None, str | None, list[str], str | None]:
    if not tokens:
        return None, country, tokens, None
    last = tokens[-1]
    places = gz.regions_in_text(last, country)
    if places:
        return places[0].region_code, places[0].country_code, tokens[:-1], last
    if gz.cities(last, country):
        return None, country, tokens, None
    fixed = gz.fuzzy_region_or_country(last)
    if fixed is None:
        return None, country, tokens, None
    if fixed.kind == "region" and country in (None, fixed.country_code):
        return fixed.region_code, fixed.country_code, tokens[:-1], None
    if fixed.kind == "country" and country is None:
        return _take_region(tokens[:-1], fixed.country_code)
    return None, country, tokens, None


def _lookup_city(token: str, country: str | None, region: str | None) -> list[gz.Place]:
    places = gz.cities(token, country, region)
    if not places and (core := metro_core(token)):
        places = gz.cities(core, country, region)
    return places


def _city_within(
    tokens: Sequence[str], country: str | None, region: str | None
) -> gz.Place | None:
    """The city nearest the region: ``123 Main St, Boston, MA`` -> Boston."""
    for token in reversed(tokens):
        place = gz.best_city(_lookup_city(token, country, region))
        if place is not None:
            return place
    return None


def _city_anywhere(tokens: Sequence[str], hint: str | None) -> gz.Place | None:
    """No country or region written: the first recognizable city."""
    for token in tokens:
        place = gz.best_city(_lookup_city(token, None, None), prefer_country=hint)
        if place is not None:
            return place
    return None


def _scope_region(place: gz.Place) -> str | None:
    return place.region_code if place.country_code in gz.SCOPE_COUNTRIES else None


def _location(city: str | None, region: str | None, country: str | None) -> Location:
    city = city or None
    return Location(
        city=city,
        region_code=region,
        country_code=country,
        normalized="|".join(gz.norm_key(part) for part in (city, region, country) if part),
    )
