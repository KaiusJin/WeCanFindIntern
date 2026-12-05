"""Job posting ingestion, search, and detail queries for WaterlooWorks."""

from __future__ import annotations

import base64
import binascii
import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

from wecanfindintern.domain.classification import normalize_tag
from wecanfindintern.domain.location import (
    CANADIAN_REGION_NAMES,
    COUNTRY_ALIASES,
    COUNTRY_NAMES,
    US_REGION_NAMES,
    format_location_display,
    normalize_region_code,
)
from wecanfindintern.waterlooworks.domain.boards import (
    WATERLOOWORKS_BOARD_OPPORTUNITY_TYPES,
    boards_for_opportunity_types,
    infer_waterloo_opportunity_type,
)
from wecanfindintern.waterlooworks.domain.canonical_jobs import canonical_job_from_normalized
from wecanfindintern.waterlooworks.domain.jobs import (
    normalize_waterlooworks_job,
    waterlooworks_salary,
)
from wecanfindintern.waterlooworks.domain.text import optional_waterlooworks_text
from wecanfindintern.waterlooworks.infrastructure.persistence.records import (
    decode_waterlooworks_job,
)
from wecanfindintern.waterlooworks.infrastructure.persistence.schema import (
    open_waterlooworks_connection,
    utc_now_iso,
)

INSERT_WATERLOOWORKS_JOB_SQL = """
    INSERT INTO waterlooworks_jobs(
        source_job_id, title, organization, division, location_text,
        city, province, country, work_mode,
        salary_min, salary_max, salary_interval, salary_currency,
        date_posted, application_deadline, application_url,
        application_delivery, application_documents, source_url,
        description, skill_tags, opportunity_type, schedule_types,
        primary_schedule_type, job_category, job_subcategories,
        requirement_tags, display_tags, classification_version,
        raw_payload, first_seen_at, last_seen_at
    ) VALUES (
        :source_job_id, :title, :organization, :division, :location_text,
        :city, :province, :country, :work_mode,
        :salary_min, :salary_max, :salary_interval, :salary_currency,
        :date_posted, :application_deadline, :application_url,
        :application_delivery, :application_documents, :source_url,
        :description, :skill_tags, :opportunity_type, :schedule_types,
        :primary_schedule_type, :job_category, :job_subcategories,
        :requirement_tags, :display_tags, :classification_version,
        :raw_payload, :first_seen_at, :last_seen_at
    )
"""


def insert_job_record(connection: sqlite3.Connection, record: dict[str, Any]) -> None:
    connection.execute(INSERT_WATERLOOWORKS_JOB_SQL, record)


def insert_board_membership(
    connection: sqlite3.Connection,
    *,
    source_job_id: str,
    board: str,
    seen_at: str,
) -> None:
    # Job content is immutable after first sighting, while relationship
    # freshness records every crawl that still observes this membership.
    connection.execute(
        """
        INSERT INTO waterlooworks_job_boards(
            source_job_id, board, first_seen_at, last_seen_at
        ) VALUES (?, ?, ?, ?)
        ON CONFLICT(source_job_id, board) DO UPDATE SET
            last_seen_at=excluded.last_seen_at
        """,
        (source_job_id, board, seen_at, seen_at),
    )


def build_storage_record(raw: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_waterlooworks_job(raw)
    canonical = canonical_job_from_normalized(normalized)
    salary = waterlooworks_salary(raw, country_code=canonical.location.country_code or "CA")
    application = raw.get("application") or {}
    payload_json = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    now = utc_now_iso()
    opportunity_type = (
        infer_waterloo_opportunity_type([optional_waterlooworks_text(raw.get("jobBoard")) or ""])
        or canonical.opportunity_type.value
    )
    display_tags = [
        opportunity_type if tag == canonical.opportunity_type.value else tag
        for tag in canonical.display_tags
    ]
    region_names = {"CA": CANADIAN_REGION_NAMES, "US": US_REGION_NAMES}.get(
        canonical.location.country_code, {}
    )
    raw_location = raw.get("location") or {}
    return {
        "source_job_id": normalized.source_job_id,
        "title": canonical.title,
        "organization": canonical.company_name,
        "division": canonical.job_function,
        "location_text": format_location_display(canonical.location, normalized.location_text),
        "city": canonical.location.city,
        "province": (
            region_names.get(canonical.location.region_code)
            or optional_waterlooworks_text(raw_location.get("province"))
            or canonical.location.region_code
        ),
        "country": (
            COUNTRY_NAMES.get(canonical.location.country_code)
            or optional_waterlooworks_text(raw_location.get("country"))
            or canonical.location.country_code
        ),
        "work_mode": canonical.work_mode.value,
        "salary_min": str(salary.minimum) if salary and salary.minimum is not None else None,
        "salary_max": str(salary.maximum) if salary and salary.maximum is not None else None,
        "salary_interval": salary.interval if salary else None,
        "salary_currency": salary.currency if salary else None,
        "date_posted": canonical.date_posted.isoformat() if canonical.date_posted else None,
        "application_deadline": optional_waterlooworks_text(application.get("deadline")),
        "application_url": canonical.direct_url,
        "application_delivery": optional_waterlooworks_text(application.get("delivery")),
        "application_documents": optional_waterlooworks_text(application.get("documentsRequired")),
        "source_url": canonical.source_url,
        "description": canonical.description,
        "skill_tags": json.dumps(canonical.skill_tags, ensure_ascii=False),
        "opportunity_type": opportunity_type,
        "schedule_types": json.dumps(canonical.schedule_types, ensure_ascii=False),
        "primary_schedule_type": canonical.primary_schedule_type,
        "job_category": canonical.job_category,
        "job_subcategories": json.dumps(canonical.job_subcategories, ensure_ascii=False),
        "requirement_tags": json.dumps(canonical.requirement_tags, ensure_ascii=False),
        "display_tags": json.dumps(list(dict.fromkeys(display_tags)), ensure_ascii=False),
        "classification_version": canonical.classification_version,
        "raw_payload": payload_json,
        "first_seen_at": now,
        "last_seen_at": now,
    }


def _encode_cursor(row_id: int) -> str:
    payload = json.dumps({"row_id": row_id}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _decode_cursor(value: str) -> int:
    try:
        padding = "=" * (-len(value) % 4)
        payload = json.loads(base64.urlsafe_b64decode(value + padding))
        row_id = int(payload["row_id"])
        if row_id < 1:
            raise ValueError
        return row_id
    except (ValueError, TypeError, KeyError, json.JSONDecodeError, binascii.Error) as error:
        raise ValueError("Invalid WaterlooWorks pagination cursor") from error


class WaterlooWorksJobRepository:
    """Stores immutable WaterlooWorks job snapshots and executes browse/detail queries."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def store_board_postings(
        self,
        run_id: str,
        board: str,
        raw_jobs: list[dict[str, Any]],
    ) -> tuple[Counter[str], list[str]]:
        outcomes: Counter[str] = Counter()
        errors: list[str] = []
        now = utc_now_iso()
        with open_waterlooworks_connection(self.path) as connection:
            for raw in raw_jobs:
                if not isinstance(raw, dict):
                    outcomes["posting_failed"] += 1
                    errors.append("unknown: invalid posting payload")
                    continue
                if raw.get("error"):
                    outcomes["posting_failed"] += 1
                    errors.append(f"{raw.get('id', 'unknown')}: {raw['error']}")
                    continue
                source_job_id = optional_waterlooworks_text(raw.get("id"))
                if not source_job_id:
                    outcomes["posting_failed"] += 1
                    errors.append("unknown: WaterlooWorks posting has no Job ID")
                    continue
                existing = connection.execute(
                    "SELECT 1 FROM waterlooworks_jobs WHERE source_job_id=?",
                    (source_job_id,),
                ).fetchone()
                if existing is not None:
                    connection.execute(
                        "UPDATE waterlooworks_jobs SET last_seen_at=? WHERE source_job_id=?",
                        (now, source_job_id),
                    )
                    insert_board_membership(
                        connection,
                        source_job_id=source_job_id,
                        board=board,
                        seen_at=now,
                    )
                    outcomes["posting_known"] += 1
                    continue
                try:
                    record = build_storage_record(raw)
                    insert_job_record(connection, record)
                except (KeyError, TypeError, ValueError) as error:
                    outcomes["posting_failed"] += 1
                    errors.append(f"{raw.get('id', 'unknown')}: {error}")
                    continue
                outcomes["posting_inserted"] += 1
                insert_board_membership(
                    connection,
                    source_job_id=source_job_id,
                    board=board,
                    seen_at=now,
                )

            connection.execute(
                """
                UPDATE waterlooworks_board_runs SET
                    status='completed', finished_at=?, discovered_count=?,
                    posting_success_count=?, posting_failed_count=?, error=?
                WHERE run_id=? AND board=?
                """,
                (
                    now,
                    len(raw_jobs),
                    outcomes["posting_inserted"],
                    outcomes["posting_failed"],
                    "; ".join(errors[:5])[:1000] or None,
                    run_id,
                    board,
                ),
            )
        return outcomes, errors

    def count_jobs(self) -> int:
        with open_waterlooworks_connection(self.path) as connection:
            row = connection.execute("SELECT COUNT(*) count FROM waterlooworks_jobs").fetchone()
        return int(row["count"])

    def known_job_ids(self) -> set[str]:
        """Return immutable WaterlooWorks Job IDs already stored locally."""

        with open_waterlooworks_connection(self.path) as connection:
            rows = connection.execute("SELECT source_job_id FROM waterlooworks_jobs").fetchall()
        return {str(row["source_job_id"]) for row in rows}

    def list_jobs(
        self,
        *,
        board: str | None = None,
        boards: list[str] | None = None,
        query: str | None = None,
        location: str | None = None,
        company: str | None = None,
        skill: str | None = None,
        category: str | None = None,
        city: str | None = None,
        region: str | None = None,
        country: str | None = None,
        work_modes: list[str] | None = None,
        opportunity_types: list[str] | None = None,
        posted_after: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
        include_description: bool = False,
    ) -> dict[str, Any]:
        predicates: list[str] = []
        params: list[Any] = []
        selected_boards = list(dict.fromkeys([*(boards or []), *([board] if board else [])]))
        if selected_boards:
            board_predicates: list[str] = []
            if "applications" in selected_boards:
                board_predicates.append(
                    "EXISTS (SELECT 1 FROM waterlooworks_applications a "
                    "WHERE a.source_job_id=j.source_job_id)"
                )
            posting_boards = [value for value in selected_boards if value != "applications"]
            if posting_boards:
                placeholders = ",".join("?" for _ in posting_boards)
                board_predicates.append(
                    "EXISTS (SELECT 1 FROM waterlooworks_job_boards b "
                    "WHERE b.source_job_id=j.source_job_id "
                    f"AND b.board IN ({placeholders}))"
                )
                params.extend(posting_boards)
            predicates.append(f"({' OR '.join(board_predicates)})")
        if query:
            predicates.append(
                "(j.source_job_id LIKE ? OR j.title LIKE ? OR "
                "j.organization LIKE ? OR j.description LIKE ?)"
            )
            term = f"%{query}%"
            params.extend([term, term, term, term])
        if location:
            predicates.append(
                "(lower(COALESCE(j.location_text, '')) LIKE ? OR "
                "lower(COALESCE(j.city, '')) LIKE ? OR "
                "lower(COALESCE(j.province, '')) LIKE ? OR "
                "lower(COALESCE(j.country, '')) LIKE ?)"
            )
            location_term = f"%{location.lower()}%"
            params.extend([location_term] * 4)
        if company:
            predicates.append("lower(j.organization) LIKE ?")
            params.append(f"%{company.lower()}%")
        if skill:
            predicates.append(
                "EXISTS (SELECT 1 FROM json_each(j.skill_tags) skill WHERE lower(skill.value)=?)"
            )
            params.append(normalize_tag(skill))
        if category:
            predicates.append("lower(j.job_category) = ?")
            params.append(normalize_tag(category))
        if city:
            predicates.append("lower(j.city) = ?")
            params.append(city.lower())
        if region:
            country_code = COUNTRY_ALIASES.get((country or "").lower())
            region_code = normalize_region_code(region, country_code)
            region_values = {region.lower()}
            if region_code:
                region_values.add(region_code.lower())
                region_name = (
                    CANADIAN_REGION_NAMES.get(region_code)
                    if country_code == "CA"
                    else US_REGION_NAMES.get(region_code)
                )
                if region_name:
                    region_values.add(region_name.lower())
            placeholders = ",".join("?" for _ in region_values)
            predicates.append(f"lower(j.province) IN ({placeholders})")
            params.extend(sorted(region_values))
        if country:
            country_code = COUNTRY_ALIASES.get(country.lower(), country.upper())
            country_values = {
                alias for alias, code in COUNTRY_ALIASES.items() if code == country_code
            }
            country_values.add(country_code.lower())
            if country_code in COUNTRY_NAMES:
                country_values.add(COUNTRY_NAMES[country_code].lower())
            placeholders = ",".join("?" for _ in country_values)
            predicates.append(f"lower(j.country) IN ({placeholders})")
            params.extend(sorted(country_values))
        if work_modes:
            placeholders = ",".join("?" for _ in work_modes)
            predicates.append(f"j.work_mode IN ({placeholders})")
            params.extend(work_modes)
        if posted_after:
            predicates.append("j.date_posted >= ?")
            params.append(posted_after)
        if opportunity_types:
            normalized_types = [
                value.strip().lower() for value in opportunity_types if value.strip()
            ] or ["__invalid_opportunity_type__"]
            type_placeholders = ",".join("?" for _ in normalized_types)
            mapped_boards = boards_for_opportunity_types(normalized_types)
            taxonomy_boards = sorted(WATERLOOWORKS_BOARD_OPPORTUNITY_TYPES)
            taxonomy_placeholders = ",".join("?" for _ in taxonomy_boards)
            if mapped_boards:
                board_placeholders = ",".join("?" for _ in mapped_boards)
                predicates.append(
                    f"((j.opportunity_type IN ({type_placeholders}) AND NOT EXISTS ("
                    "SELECT 1 FROM waterlooworks_job_boards b "
                    "WHERE b.source_job_id=j.source_job_id "
                    f"AND b.board IN ({taxonomy_placeholders}))) OR EXISTS ("
                    "SELECT 1 FROM waterlooworks_job_boards b "
                    "WHERE b.source_job_id=j.source_job_id "
                    f"AND b.board IN ({board_placeholders})))"
                )
                params.extend([*normalized_types, *taxonomy_boards, *mapped_boards])
            else:
                predicates.append(
                    f"(j.opportunity_type IN ({type_placeholders}) AND NOT EXISTS ("
                    "SELECT 1 FROM waterlooworks_job_boards b "
                    "WHERE b.source_job_id=j.source_job_id "
                    f"AND b.board IN ({taxonomy_placeholders})))"
                )
                params.extend([*normalized_types, *taxonomy_boards])
        where = f"WHERE {' AND '.join(predicates)}" if predicates else ""
        with open_waterlooworks_connection(self.path) as connection:
            summary = connection.execute(
                f"""
                SELECT COUNT(*) count, MAX(j.last_seen_at) last_updated_at
                FROM waterlooworks_jobs j {where}
                """,
                params,
            ).fetchone()
            select_predicates = list(predicates)
            select_params = list(params)
            if cursor:
                select_predicates.append("j.rowid < ?")
                select_params.append(_decode_cursor(cursor))
            select_where = f"WHERE {' AND '.join(select_predicates)}" if select_predicates else ""
            rows = connection.execute(
                f"""
                SELECT j.*, j.rowid AS pagination_rowid,
                    a.app_status AS application_status,
                    a.submitted_at AS application_submitted_at,
                    a.term AS application_term,
                    a.job_status AS application_job_status,
                    a.openings AS application_openings,
                    a.submitted_by AS application_submitted_by,
                    a.application_deadline AS submitted_application_deadline,
                    (SELECT json_group_array(board) FROM (
                        SELECT board FROM waterlooworks_job_boards b
                        WHERE b.source_job_id=j.source_job_id
                        ORDER BY board
                    )) boards
                FROM waterlooworks_jobs j
                LEFT JOIN waterlooworks_applications a USING (source_job_id)
                {select_where}
                ORDER BY j.rowid DESC
                LIMIT ?
                """,
                [*select_params, limit + 1],
            ).fetchall()
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        items = [
            decode_waterlooworks_job(
                row,
                include_description=include_description,
            )
            for row in page_rows
        ]
        next_cursor = (
            _encode_cursor(int(page_rows[-1]["pagination_rowid"]))
            if has_more and page_rows
            else None
        )
        return {
            "schema_version": "waterlooworks-job-page.v1",
            "items": items,
            "total_count": int(summary["count"]),
            "last_updated_at": summary["last_updated_at"],
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    def get_job(self, source_job_id: str) -> dict[str, Any] | None:
        with open_waterlooworks_connection(self.path) as connection:
            row = connection.execute(
                """
                SELECT j.*, a.app_status AS application_status,
                       a.submitted_at AS application_submitted_at,
                       a.term AS application_term,
                       a.job_status AS application_job_status,
                       a.openings AS application_openings,
                       a.submitted_by AS application_submitted_by,
                       a.application_deadline AS submitted_application_deadline,
                       (SELECT json_group_array(board) FROM (
                            SELECT board FROM waterlooworks_job_boards b
                            WHERE b.source_job_id=j.source_job_id
                            ORDER BY board
                       )) AS boards
                FROM waterlooworks_jobs j
                LEFT JOIN waterlooworks_applications a USING (source_job_id)
                WHERE j.source_job_id=?
                """,
                (source_job_id,),
            ).fetchone()
        if row is None:
            return None
        return decode_waterlooworks_job(row)

    def count_source_ids(self, source_job_ids: list[str]) -> int:
        if not source_job_ids:
            return 0
        placeholders = ",".join("?" for _ in source_job_ids)
        with open_waterlooworks_connection(self.path) as connection:
            return connection.execute(
                f"SELECT COUNT(*) count FROM waterlooworks_jobs "
                f"WHERE source_job_id IN ({placeholders})",
                source_job_ids,
            ).fetchone()["count"]

    def latest_job_update_at(self) -> str | None:
        """Return the most recent timestamp at which a stored job was seen."""

        with open_waterlooworks_connection(self.path) as connection:
            row = connection.execute(
                "SELECT MAX(last_seen_at) AS last_seen_at FROM waterlooworks_jobs"
            ).fetchone()
        return row["last_seen_at"] if row and row["last_seen_at"] else None
