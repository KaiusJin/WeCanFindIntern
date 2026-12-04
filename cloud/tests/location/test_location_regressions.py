"""Real location strings that used to be misread.

Each case comes from the SimplifyJobs listings or from LinkedIn/ATS formats.
"""

import pytest

from cloud.location import is_remote_location, parse_location


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # US states named like foreign regions.
        ("Florida", (None, "FL", "US")),
        ("Montana", (None, "MT", "US")),
        ("Maryland", (None, "MD", "US")),
        ("Georgia", (None, "GA", "US")),
        # Small towns named like English districts.
        ("Greenwich, CT", ("Greenwich", "CT", "US")),
        ("Bedford, MA", ("Bedford", "MA", "US")),
        ("Lincolnshire, IL", ("Lincolnshire", "IL", "US")),
        ("Sheffield, OH", ("Sheffield", "OH", "US")),
        # State codes that are also ISO country codes (IL Israel, MN Mongolia...).
        ("Rosemont, IL", ("Rosemont", "IL", "US")),
        ("Markham, IL", ("Markham", "IL", "US")),
        ("Dayton, MN", ("Dayton", "MN", "US")),
        ("Warsaw, IN", ("Warsaw", "IN", "US")),
        ("Ardmore, PA", ("Ardmore", "PA", "US")),
        # A written state wins over a bigger same-named city elsewhere.
        ("Tarrytown, NY", ("Tarrytown", "NY", "US")),
        ("Victor, NY", ("Victor", "NY", "US")),
        ("Brisbane, CA", ("Brisbane", "CA", "US")),
        # Unknown town keeps its written state.
        ("Villanova, PA", ("Villanova", "PA", "US")),
        # Bare US city names that are also foreign places.
        ("San Jose", ("San Jose", "CA", "US")),
        ("Santa Clara", ("Santa Clara", "CA", "US")),
        ("South SF", ("South San Francisco", "CA", "US")),
        # Work-mode labels, prefixes and odd separators.
        ("Hybrid - Toronto, ON", ("Toronto", "ON", "CA")),
        ("Chicago, IL (On-site)", ("Chicago", "IL", "US")),
        ("USA - New York, NY", ("New York City", "NY", "US")),
        ("US-CA-San Jose", ("San Jose", "CA", "US")),
        ("US, CA, Santa Clara", ("Santa Clara", "CA", "US")),
        ("Kitchener-Waterloo", ("Kitchener", "ON", "CA")),
        ("Boston, MA 02110", ("Boston", "MA", "US")),
        # A metro area around one city is that city, however it is written.
        ("Greater Seattle Area", ("Seattle", "WA", "US")),
        ("Greater Seattle", ("Seattle", "WA", "US")),
        ("Greater Toronto Area", ("Toronto", "ON", "CA")),
        ("Greater Toronto", ("Toronto", "ON", "CA")),
        ("GTA", ("Toronto", "ON", "CA")),
        ("Metro Vancouver", ("Vancouver", "BC", "CA")),
        ("NYC Metro", ("New York City", "NY", "US")),
        ("DC Metro", ("Washington", "DC", "US")),
        # Areas spanning several cities keep their own name.
        ("Bay Area", ("San Francisco Bay Area", "CA", "US")),
        ("DFW", ("Dallas-Fort Worth", "TX", "US")),
        # "CA" after a Canadian city is the country.
        ("Toronto, CA", ("Toronto", "ON", "CA")),
        # ...and "DE" after a German city is Germany, not Delaware.
        ("Berlin, DE", ("Berlin", None, "DE")),
        ("London, England", ("London", None, "GB")),
        # A foreign region's name does not take a US city away.
        ("San Jose", ("San Jose", "CA", "US")),
    ],
)
def test_location_regressions(text, expected):
    location = parse_location(text)
    assert (location.city, location.region_code, location.country_code) == expected


@pytest.mark.parametrize(
    "text",
    ["Remote in USA", "Remote in Canada", "Remote - UK", "US Remote", "Remote - Worldwide"],
)
def test_remote_has_no_country(text):
    location = parse_location(text)
    assert is_remote_location(location)
    assert (location.city, location.region_code, location.country_code) == (None, None, None)


@pytest.mark.parametrize("text", ["Multiple Locations", "N/A", "   "])
def test_placeholders_are_empty(text):
    assert parse_location(text).normalized == ""


def test_out_of_scope_places_are_still_recognized():
    assert parse_location("London, UK").country_code == "GB"
    assert parse_location("Zürich, Switzerland").country_code == "CH"
    assert parse_location("Bengaluru, Karnataka, India").country_code == "IN"
    assert parse_location("South America").country_code is None


def test_known_country_only_settles_bare_names():
    assert parse_location("London", known_country="Canada").country_code == "CA"
    assert parse_location("London").country_code == "GB"
    assert parse_location("London, UK", known_country="Canada").country_code == "GB"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hybrid (Remote 2 days/week), Toronto, ON", ("Toronto", "ON", "CA")),
        ("Remote - Hybrid, Seattle, WA", ("Seattle", "WA", "US")),
        ("Toronto, ON (Hybrid)", ("Toronto", "ON", "CA")),
    ],
)
def test_hybrid_is_its_place_not_remote(text, expected):
    location = parse_location(text)
    assert not is_remote_location(location)
    assert (location.city, location.region_code, location.country_code) == expected


def test_hybrid_without_a_place_is_unknown_not_remote():
    assert parse_location("Hybrid remote").normalized == ""
