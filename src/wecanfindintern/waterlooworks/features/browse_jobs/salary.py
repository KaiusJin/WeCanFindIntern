"""Salary projection for WaterlooWorks postings, which keep their own interval and currency."""

from __future__ import annotations

from decimal import Decimal

from wecanfindintern.domain.normalization import annualize_salary, to_decimal
from wecanfindintern.waterlooworks.features.browse_jobs.schemas import WaterlooWorksSalary


def salary_response(
    *,
    interval: str | None,
    minimum: Decimal | str | int | float | None,
    maximum: Decimal | str | int | float | None,
    currency: str | None,
) -> WaterlooWorksSalary | None:
    minimum_value = to_decimal(minimum)
    maximum_value = to_decimal(maximum)
    if minimum_value is None and maximum_value is None:
        return None
    return WaterlooWorksSalary(
        interval=interval,
        minimum=minimum_value,
        maximum=maximum_value,
        currency=currency,
        annualized_minimum=annualize_salary(minimum_value, interval),
        annualized_maximum=annualize_salary(maximum_value, interval),
    )
