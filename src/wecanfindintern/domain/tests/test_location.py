"""Tests for deterministic location parsing and display-name composition."""

from wecanfindintern.domain.location import clean_location_display, parse_location


def test_canadian_city_full_form():
    location = parse_location("Toronto, Ontario, Canada")
    assert location.city == "Toronto"
    assert location.region_code == "ON"
    assert location.country_code == "CA"


def test_canadian_city_code_form():
    location = parse_location("Toronto, ON, CA")
    assert location.city == "Toronto"
    assert location.region_code == "ON"
    assert location.country_code == "CA"


def test_ontario_typos_are_normalized():
    for typo in ("Waterloo, Ontraio, Canada", "Toronto, Ontairo"):
        location = parse_location(typo)
        assert location.region_code == "ON", typo


def test_us_city_without_country():
    location = parse_location("New York, NY")
    assert location.city == "New York City"
    assert location.region_code == "NY"
    assert location.country_code == "US"


def test_remote_with_country_normalizes_to_remote():
    location = parse_location("Remote, US")
    assert location.city is None
    assert location.region_code is None
    assert location.country_code is None
    assert location.normalized == "remote"


def test_remote_alone_is_fully_remote():
    location = parse_location("Work from home")
    assert location.city is None
    assert location.region_code is None
    assert location.country_code is None
    assert location.normalized == "remote"


def test_area_phrase_resolves_to_metro_region():
    location = parse_location("Greater Toronto Area, Canada")
    assert location.city == "Greater Toronto Area"
    assert location.region_code == "ON"
    assert location.country_code == "CA"


def test_puerto_rico_is_a_us_territory():
    location = parse_location("San Juan, PR, US")
    assert location.city == "San Juan"
    assert location.region_code == "PR"
    assert location.country_code == "US"


def test_montreal_normalizes_to_ascii_for_quebec():
    location = parse_location("Montréal, Quebec, Canada")
    assert location.city == "Montreal"
    assert location.region_code == "QC"


def test_country_only_row():
    location = parse_location("United States")
    assert location.city is None
    assert location.region_code is None
    assert location.country_code == "US"


def test_international_location_is_recognized_globally():
    location = parse_location("London, England")
    assert location.city == "London"
    assert location.region_code == "ENG"
    assert location.country_code == "GB"


def test_unrecognized_location_is_untouched():
    location = parse_location("Nowhereville, Zyxland")
    assert location.city == "Nowhereville"
    assert location.country_code is None


def test_clean_location_display_uses_full_canonical_names():
    assert clean_location_display("Toronto, ON, CA") == "Toronto, Ontario, Canada"
    assert clean_location_display("New York, NY") == "New York City, New York, United States"
    assert clean_location_display("Remote, US") == "Remote"


def test_clean_location_display_formats_international_and_preserves_unknown():
    assert clean_location_display("London, England") == "London, England, United Kingdom"
    assert clean_location_display("Nowhereville, Zyxland") == "Nowhereville, Zyxland"
