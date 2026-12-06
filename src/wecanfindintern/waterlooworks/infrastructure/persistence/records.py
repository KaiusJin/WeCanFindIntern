"""Shared decoding for rows read from the WaterlooWorks SQLite library."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from wecanfindintern.waterlooworks.domain.boards import (
    WATERLOOWORKS_BOARD_LABELS,
    resolve_waterloo_opportunity_type,
)
from wecanfindintern.waterlooworks.domain.text import optional_waterlooworks_text

JSON_LIST_FIELDS = (
    "skill_tags",
    "schedule_types",
    "job_subcategories",
    "requirement_tags",
    "display_tags",
)


_OPENINGS_FIELD_NAMES = (
    "job openings",
    "number of positions",
    "openings",
    "positions available",
)


def _extract_overview_openings(raw_payload: Any) -> str | None:
    if not raw_payload:
        return None
    payload = raw_payload
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError):
            return None
    if not isinstance(payload, Mapping):
        return None
    overview = payload.get("overviewFields")
    if not isinstance(overview, Mapping):
        return None
    lowered = {str(k).strip().lower(): v for k, v in overview.items()}
    for name in _OPENINGS_FIELD_NAMES:
        value = optional_waterlooworks_text(lowered.get(name))
        if value:
            return value
    return None


def decode_waterlooworks_job(
    row: Mapping[str, Any], *, include_description: bool = True
) -> dict[str, Any]:
    """Return the canonical read-side dictionary for one stored job row."""

    item = dict(row)
    boards = item.get("boards")
    if isinstance(boards, str):
        try:
            boards = json.loads(boards or "[]")
        except (TypeError, ValueError):
            boards = []
    item["boards"] = sorted(set(boards or []))
    item["board_labels"] = {
        board: WATERLOOWORKS_BOARD_LABELS.get(board, board.replace("_", " ").title())
        for board in item["boards"]
    }
    item["opportunity_type"] = resolve_waterloo_opportunity_type(
        item.get("opportunity_type"), item["boards"]
    )
    # This is already Toronto-local display text. Keep it verbatim instead of
    # converting through UTC or discarding its time-of-day.
    item["application_deadline"] = optional_waterlooworks_text(item.get("application_deadline"))
    alias_map = {
        "term": "application_term",
        "app_status": "application_status",
        "job_status": "application_job_status",
        "openings": "application_openings",
        "submitted_at": "application_submitted_at",
        "submitted_by": "application_submitted_by",
    }
    for stored_name, public_name in alias_map.items():
        if public_name not in item and stored_name in item:
            item[public_name] = item.get(stored_name)
        item.pop(stored_name, None)
    for key in JSON_LIST_FIELDS:
        value = item.get(key)
        if isinstance(value, str):
            try:
                value = json.loads(value or "[]")
            except (TypeError, ValueError):
                value = []
        item[key] = list(value or [])
    if not optional_waterlooworks_text(item.get("application_openings")):
        fallback_openings = _extract_overview_openings(item.get("raw_payload"))
        if fallback_openings:
            item["application_openings"] = fallback_openings
    for internal_key in (
        "raw_payload",
        "payload_hash",
        "pagination_rowid",
        "_sort_deadline",
        "_sort_salary",
        "_sort_relevance",
        "salary_text",
        "updated_at",
    ):
        item.pop(internal_key, None)
    if not include_description:
        item.pop("description", None)
    return item
