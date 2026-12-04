"""Structured collection locations and provider-specific query formatting."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from cloud.location import COUNTRY_NAMES, REGION_NAMES, SCOPE_COUNTRIES


class CollectionLocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str | None = None
    region_code: str | None = None
    country_code: str

    @field_validator("country_code", "region_code")
    @classmethod
    def uppercase_code(cls, value: str | None) -> str | None:
        return value.upper() if value else None

    @field_validator("country_code")
    @classmethod
    def supported_country(cls, value: str) -> str:
        if value not in SCOPE_COUNTRIES:
            raise ValueError(f"unsupported collection country: {value}")
        return value

    def validate_region(self) -> None:
        if self.region_code and (self.country_code, self.region_code) not in REGION_NAMES:
            raise ValueError(
                f"unknown region {self.region_code} for country {self.country_code}"
            )


def provider_location(value: str | dict[str, Any], source: str) -> str:
    """Translate one stable location object into the provider's query convention."""

    if isinstance(value, str):
        return value
    location = CollectionLocation.model_validate(value)
    location.validate_region()
    country_name = COUNTRY_NAMES[location.country_code]
    region_name = REGION_NAMES.get((location.country_code, location.region_code))
    if source == "indeed":
        return (
            ", ".join(item for item in (location.city, location.region_code) if item)
            or country_name
        )
    return ", ".join(item for item in (location.city, region_name, country_name) if item)


def resolve_query_location(values: dict[str, Any], source: str) -> dict[str, Any]:
    resolved = dict(values)
    location = resolved.get("location")
    if isinstance(location, (str, dict)):
        resolved["location"] = provider_location(location, source)
    return resolved
