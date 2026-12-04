"""Structured board fields and postings that list several places."""

import pytest

from cloud.location import (
    in_scope,
    is_remote_location,
    parse_places,
    primary_location,
    remote_location,
    resolve_location,
)
from cloud.location.text import split_places


def test_structured_fields_are_trusted():
    location = resolve_location(city="Toronto", region="ON", country="CA")
    assert (location.city, location.region_code, location.country_code) == ("Toronto", "ON", "CA")


def test_structured_region_name_and_country_name():
    location = resolve_location(city="Toronto", region="Ontario", country="Canada")
    assert (location.region_code, location.country_code) == ("ON", "CA")


def test_structured_country_fills_in_from_text():
    location = resolve_location(country="United Kingdom", text="London")
    assert (location.city, location.country_code) == ("London", "GB")


def test_structured_two_letter_country_is_a_country():
    # In a country field "IL" is Israel; in free text it would be Illinois.
    assert resolve_location(country="IL").country_code == "IL"


def test_structured_unknown_city_keeps_the_fields():
    location = resolve_location(city="Smallville", region="KS", country="US")
    assert (location.city, location.region_code, location.country_code) == (
        "Smallville",
        "KS",
        "US",
    )


def test_structured_remote_city():
    assert is_remote_location(resolve_location(city="Remote", country="US"))


def test_structured_without_country_parses_the_parts():
    location = resolve_location(city="Austin", region=None, country=None, text="Austin, TX")
    assert (location.region_code, location.country_code) == ("TX", "US")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("New York, NY; Toronto, Ontario, Canada", ["New York, NY", "Toronto, Ontario, Canada"]),
        ("Toronto / Remote", ["Toronto", "Remote"]),
        ("Hybrid (Remote 2 days/week), Toronto", ["Hybrid (Remote 2 days/week), Toronto"]),
        ("New York or San Francisco", ["New York", "San Francisco"]),
        ("St. John's, Newfoundland and Labrador", ["St. John's, Newfoundland and Labrador"]),
        ("Multiple Locations", []),
    ],
)
def test_split_places(text, expected):
    assert split_places(text) == expected


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (["Palo Alto, CA"], ("US", "CA")),
        (["London, UK; Toronto, ON"], ("CA", "ON")),
        (["London, UK", "Remote in USA"], (None, None)),
        (["Seattle, San Francisco, New York City"], ("US", "WA")),
    ],
)
def test_primary_location_is_first_in_scope(texts, expected):
    location = primary_location(parse_places(texts))
    assert location is not None
    assert (location.country_code, location.region_code) == expected


def test_out_of_scope_posting_has_no_primary_location():
    assert primary_location(parse_places(["London, UK", "Bangalore, India"])) is None


def test_remote_is_always_in_scope():
    assert in_scope(remote_location())
    assert in_scope(parse_places(["Remote - UK"])[0])
