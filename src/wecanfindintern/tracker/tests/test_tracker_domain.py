"""Pure domain unit tests for Application Tracker invariants (zero I/O)."""

from __future__ import annotations

import pytest

from wecanfindintern.tracker.domain.rules import (
    can_unbookmark_stage,
    compute_response_rate,
    format_external_status_event,
    format_stage_change_event,
    guard_platform_bookmark_update,
    resolve_bookmark_source_type,
    stage_timestamp_column,
)
from wecanfindintern.tracker.models import ApplicationStage, TrackerOrigin


def test_platform_bookmark_update_allows_only_workflow_fields() -> None:
    guard_platform_bookmark_update(TrackerOrigin.PLATFORM_BOOKMARK.value, {"stage", "applied_at"})
    guard_platform_bookmark_update(TrackerOrigin.CUSTOM.value, {"title", "company_name"})
    with pytest.raises(ValueError, match="read-only: company_name, title"):
        guard_platform_bookmark_update(
            TrackerOrigin.PLATFORM_BOOKMARK.value, {"stage", "title", "company_name"}
        )


def test_unbookmark_allowed_only_for_interested_stage() -> None:
    assert can_unbookmark_stage("interested") is True
    assert can_unbookmark_stage("applied") is False
    assert can_unbookmark_stage("offer") is False


def test_stage_timestamp_and_source_mapping() -> None:
    assert stage_timestamp_column(ApplicationStage.INTERESTED) is None
    assert stage_timestamp_column(ApplicationStage.APPLIED) == "applied_at"
    assert stage_timestamp_column(ApplicationStage.OFFER) == "offer_at"
    assert resolve_bookmark_source_type("Google_Jobs") == "google"
    assert resolve_bookmark_source_type("unknown_board") == "wecanfindintern"


def test_event_formatters_and_response_rate() -> None:
    assert format_stage_change_event("interested", ApplicationStage.APPLIED) == (
        "Applied",
        "Interested → Applied",
    )
    assert format_external_status_event(None, "Applied") == (
        "WaterlooWorks status updated",
        "Not previously synced → Applied",
    )
    assert compute_response_rate(3, 7) == 42.9
    assert compute_response_rate(0, 0) == 0.0
