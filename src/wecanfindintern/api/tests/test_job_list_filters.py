"""JobListFilters parsing."""


def test_job_list_filters_recruiting_term_parsing() -> None:
    from wecanfindintern.catalog.models import JobListFilters

    filters1 = JobListFilters(recruiting_term="Summer 2027")
    assert filters1.season == "summer"
    assert filters1.recruiting_year == 2027

    filters2 = JobListFilters(season="FALL", recruiting_year=2026)
    assert filters2.season == "fall"
    assert filters2.recruiting_year == 2026

    filters3 = JobListFilters(recruiting_term="winter_2028")
    assert filters3.season == "winter"
    assert filters3.recruiting_year == 2028


def test_job_list_filters_hourly_salary() -> None:
    from decimal import Decimal

    from wecanfindintern.catalog.models import JobListFilters

    filters = JobListFilters(hourly_salary_min=Decimal("25.50"), hourly_salary_max=Decimal("50.00"))
    assert filters.hourly_salary_min == Decimal("25.50")
    assert filters.hourly_salary_max == Decimal("50.00")


def test_job_list_filters_normalize_multiple_facet_values() -> None:
    from wecanfindintern.catalog.models import JobListFilters

    filters = JobListFilters(
        countries=["ca", "US", "ca"],
        regions=["on,ca", "ny,us"],
        cities=["Toronto", "New York"],
        work_modes=["remote", "hybrid"],
        categories=["software_development", "data_analytics"],
        skills=["python", "react"],
        recruiting_terms=["Summer 2027", "Fall 2026"],
    )

    assert filters.countries == ["CA", "US"]
    assert filters.regions == ["ON,CA", "NY,US"]
    assert filters.work_modes == ["remote", "hybrid"]
    assert filters.recruiting_terms == ["Summer 2027", "Fall 2026"]


def test_job_list_filters_have_no_removed_feed_filters() -> None:
    from wecanfindintern.catalog.models import JobListFilters

    removed = {
        "employment_type",
        "opportunity_type",
        "opportunity_types",
        "schedule_type",
        "schedule_types",
        "currency",
        "salary_min",
        "annual_salary_min",
        "annual_salary_max",
    }
    assert removed.isdisjoint(JobListFilters.model_fields)
