"""Job posting ingestion, search, and detail queries for WaterlooWorks."""

from __future__ import annotations

import base64
import binascii
import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

from wecanfindintern.db.helpers import (
    build_fts5_query,
    build_fuzzy_fts5_query,
    paginate_semantic_rows,
)
from wecanfindintern.domain.classification import normalize_tag
from wecanfindintern.domain.location import (
    CANADIAN_REGION_NAMES,
    COUNTRY_NAMES,
    US_REGION_NAMES,
    expand_country_filter_values,
    expand_region_filter_values,
    format_location_display,
)
from wecanfindintern.waterlooworks.domain.boards import (
    WATERLOOWORKS_BOARD_OPPORTUNITY_TYPES,
    boards_for_opportunity_types,
    infer_waterloo_opportunity_type,
)
from wecanfindintern.waterlooworks.domain.canonical_jobs import canonical_job_from_normalized
from wecanfindintern.waterlooworks.domain.dates import (
    parse_waterlooworks_date,
    parse_waterlooworks_datetime,
)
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


_HOURLY_SALARY_EXPR = """COALESCE(
    CASE lower(COALESCE(j.salary_interval, 'hourly'))
        WHEN 'hourly' THEN CAST(COALESCE(j.salary_max, j.salary_min) AS REAL)
        WHEN 'weekly' THEN CAST(COALESCE(j.salary_max, j.salary_min) AS REAL) / 40.0
        WHEN 'monthly' THEN CAST(COALESCE(j.salary_max, j.salary_min) AS REAL) / 173.3333
        WHEN 'yearly' THEN CAST(COALESCE(j.salary_max, j.salary_min) AS REAL) / 2080.0
        ELSE CAST(COALESCE(j.salary_max, j.salary_min) AS REAL)
    END,
    -1.0
)"""


def _deadline_sort_key(value: str | None) -> str:
    dt = parse_waterlooworks_datetime(value)
    if dt is not None:
        return dt.isoformat()
    parsed_date = parse_waterlooworks_date(value)
    if parsed_date is not None:
        return f"{parsed_date.isoformat()}T23:59:59+00:00"
    return "9999-12-31T23:59:59+00:00"


_WW_FTS_RANK_EXPR = "(-bm25(waterlooworks_jobs_fts, 12.0, 10.0, 10.0, 5.0, 5.0, 1.5))"


def _encode_cursor(
    row_id: int,
    *,
    sort: str = "newest",
    deadline: str | None = None,
    salary: float | None = None,
    relevance: float | None = None,
) -> str:
    cursor_data: dict[str, Any] = {"row_id": row_id}
    if sort != "newest":
        cursor_data["sort"] = sort
    if deadline is not None:
        cursor_data["deadline"] = deadline
    if salary is not None:
        cursor_data["salary"] = salary
    if relevance is not None:
        cursor_data["relevance"] = relevance
    payload = json.dumps(cursor_data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _decode_cursor(value: str) -> tuple[int, str, str | None, float | None, float | None]:
    try:
        padding = "=" * (-len(value) % 4)
        payload = json.loads(base64.urlsafe_b64decode(value + padding))
        row_id = int(payload["row_id"])
        if row_id < 1:
            raise ValueError
        sort = str(payload.get("sort") or "newest")
        deadline = payload.get("deadline")
        salary = float(payload["salary"]) if payload.get("salary") is not None else None
        relevance = float(payload["relevance"]) if payload.get("relevance") is not None else None
        return (
            row_id,
            sort,
            (str(deadline) if deadline is not None else None),
            salary,
            relevance,
        )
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

    def count_jobs_by_board(self) -> dict[str, int]:
        with open_waterlooworks_connection(self.path) as connection:
            rows = connection.execute(
                "SELECT board, COUNT(*) AS count FROM waterlooworks_job_boards GROUP BY board"
            ).fetchall()
        return {str(row["board"]): int(row["count"]) for row in rows}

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
        sort: str = "newest",
        semantic_ranks: dict[str, float] | None = None,
        limit: int = 50,
        cursor: str | None = None,
        include_description: bool = False,
    ) -> dict[str, Any]:
        if sort not in {"newest", "relevance", "deadline_asc", "salary_desc"}:
            raise ValueError(f"Unsupported WaterlooWorks sort: {sort}")
        use_semantic = semantic_ranks is not None
        if use_semantic and not semantic_ranks:
            return {
                "schema_version": "waterlooworks-job-page.v1",
                "items": [],
                "total_count": 0,
                "last_updated_at": None,
                "next_cursor": None,
                "has_more": False,
            }
        fts_query = build_fts5_query(query) if (query and not use_semantic) else ""
        if query and not use_semantic and not fts_query:
            return {
                "schema_version": "waterlooworks-job-page.v1",
                "items": [],
                "total_count": 0,
                "last_updated_at": None,
                "next_cursor": None,
                "has_more": False,
            }
        use_fts = bool(fts_query)
        predicates: list[str] = []
        params: list[Any] = []
        if use_fts:
            predicates.append("waterlooworks_jobs_fts MATCH ?")
            params.append(fts_query)
        elif use_semantic and semantic_ranks:
            placeholders = ",".join("?" for _ in semantic_ranks)
            predicates.append(f"j.source_job_id IN ({placeholders})")
            params.extend(semantic_ranks.keys())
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
            region_values = expand_region_filter_values(region, country)
            placeholders = ",".join("?" for _ in region_values)
            predicates.append(f"lower(j.province) IN ({placeholders})")
            params.extend(region_values)
        if country:
            country_values = expand_country_filter_values(country)
            placeholders = ",".join("?" for _ in country_values)
            predicates.append(f"lower(j.country) IN ({placeholders})")
            params.extend(country_values)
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
        if use_semantic and semantic_ranks is not None:
            return self._list_semantic_jobs(
                semantic_ranks=semantic_ranks,
                where=where,
                params=params,
                sort=sort,
                limit=limit,
                cursor=cursor,
                include_description=include_description,
            )
        from_clause = (
            "FROM waterlooworks_jobs_fts "
            "JOIN waterlooworks_jobs j ON j.rowid = waterlooworks_jobs_fts.rowid"
            if use_fts
            else "FROM waterlooworks_jobs j"
        )
        relevance_sort = bool(use_fts and sort == "relevance")
        with open_waterlooworks_connection(self.path) as connection:
            if sort == "deadline_asc":
                connection.create_function(
                    "ww_deadline_key", 1, _deadline_sort_key, deterministic=True
                )
            summary_sql = f"""
                SELECT COUNT(*) count, MAX(j.last_seen_at) last_updated_at
                {from_clause} {where}
                """
            select_predicates = list(predicates)
            select_params = list(params)
            deadline_expr = (
                "ww_deadline_key(COALESCE(a.application_deadline, j.application_deadline))"
            )
            if cursor:
                (
                    cursor_rowid,
                    cursor_sort,
                    cursor_deadline,
                    cursor_salary,
                    cursor_relevance,
                ) = _decode_cursor(cursor)
                effective_cursor_sort = "relevance" if relevance_sort else (
                    "newest" if sort == "relevance" else sort
                )
                if cursor_sort != effective_cursor_sort:
                    raise ValueError("WaterlooWorks pagination cursor does not match sort order")
                if relevance_sort:
                    if cursor_relevance is None:
                        raise ValueError("Invalid WaterlooWorks relevance cursor")
                    select_predicates.append(
                        f"({_WW_FTS_RANK_EXPR} < ? OR "
                        f"({_WW_FTS_RANK_EXPR} = ? AND j.rowid < ?))"
                    )
                    select_params.extend([cursor_relevance, cursor_relevance, cursor_rowid])
                elif sort == "deadline_asc":
                    if cursor_deadline is None:
                        raise ValueError("Invalid WaterlooWorks deadline cursor")
                    select_predicates.append(
                        f"({deadline_expr} > ? OR ({deadline_expr} = ? AND j.rowid < ?))"
                    )
                    select_params.extend([cursor_deadline, cursor_deadline, cursor_rowid])
                elif sort == "salary_desc":
                    if cursor_salary is None:
                        raise ValueError("Invalid WaterlooWorks salary cursor")
                    select_predicates.append(
                        f"({_HOURLY_SALARY_EXPR} < ? OR "
                        f"({_HOURLY_SALARY_EXPR} = ? AND j.rowid < ?))"
                    )
                    select_params.extend([cursor_salary, cursor_salary, cursor_rowid])
                else:
                    select_predicates.append("j.rowid < ?")
                    select_params.append(cursor_rowid)
            select_where = f"WHERE {' AND '.join(select_predicates)}" if select_predicates else ""
            if relevance_sort:
                sort_select = f", {_WW_FTS_RANK_EXPR} AS _sort_relevance"
                order_by = "_sort_relevance DESC, j.rowid DESC"
            elif sort == "deadline_asc":
                sort_select = f", {deadline_expr} AS _sort_deadline"
                order_by = "_sort_deadline ASC, j.rowid DESC"
            elif sort == "salary_desc":
                sort_select = f", {_HOURLY_SALARY_EXPR} AS _sort_salary"
                order_by = "_sort_salary DESC, j.rowid DESC"
            else:
                sort_select = ""
                order_by = "j.rowid DESC"
            select_sql = f"""
                SELECT j.*, j.rowid AS pagination_rowid{sort_select},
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
                {from_clause}
                LEFT JOIN waterlooworks_applications a USING (source_job_id)
                {select_where}
                ORDER BY {order_by}
                LIMIT ?
                """
            summary = connection.execute(summary_sql, params).fetchone()
            rows = connection.execute(select_sql, [*select_params, limit + 1]).fetchall()
            if use_fts and query and int(summary["count"]) == 0:
                fuzzy_query = build_fuzzy_fts5_query(
                    connection, "waterlooworks_jobs_fts_vocab", query
                )
                if fuzzy_query and fuzzy_query != fts_query:
                    fuzzy_params = [fuzzy_query, *params[1:]]
                    fuzzy_select_params = [fuzzy_query, *select_params[1:]]
                    summary = connection.execute(summary_sql, fuzzy_params).fetchone()
                    rows = connection.execute(
                        select_sql, [*fuzzy_select_params, limit + 1]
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
        next_cursor = None
        if has_more and page_rows:
            last = page_rows[-1]
            cursor_sort_mode = (
                "relevance"
                if relevance_sort
                else ("newest" if sort == "relevance" else sort)
            )
            next_cursor = _encode_cursor(
                int(last["pagination_rowid"]),
                sort=cursor_sort_mode,
                deadline=(str(last["_sort_deadline"]) if sort == "deadline_asc" else None),
                salary=(float(last["_sort_salary"]) if sort == "salary_desc" else None),
                relevance=(float(last["_sort_relevance"]) if relevance_sort else None),
            )
        return {
            "schema_version": "waterlooworks-job-page.v1",
            "items": items,
            "total_count": int(summary["count"]),
            "last_updated_at": summary["last_updated_at"],
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    def _list_semantic_jobs(
        self,
        *,
        semantic_ranks: dict[str, float],
        where: str,
        params: list[Any],
        sort: str,
        limit: int,
        cursor: str | None,
        include_description: bool,
    ) -> dict[str, Any]:
        with open_waterlooworks_connection(self.path) as connection:
            if sort == "deadline_asc":
                connection.create_function(
                    "ww_deadline_key", 1, _deadline_sort_key, deterministic=True
                )
            rows = connection.execute(
                f"""
                SELECT j.*, j.rowid AS pagination_rowid,
                    {_HOURLY_SALARY_EXPR} AS _sort_salary,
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
                {where}
                """,
                params,
            ).fetchall()

        last_updated_at = max((row["last_seen_at"] for row in rows), default=None)
        if sort == "deadline_asc":
            rows.sort(
                key=lambda r: (
                    _deadline_sort_key(
                        r["submitted_application_deadline"] or r["application_deadline"]
                    ),
                    -semantic_ranks.get(str(r["source_job_id"]), 0.0),
                )
            )
        elif sort == "salary_desc":
            rows.sort(
                key=lambda r: (
                    float(r["_sort_salary"]),
                    semantic_ranks.get(str(r["source_job_id"]), 0.0),
                ),
                reverse=True,
            )
        else:
            rows.sort(
                key=lambda r: (
                    semantic_ranks.get(str(r["source_job_id"]), 0.0),
                    int(r["pagination_rowid"]),
                ),
                reverse=True,
            )

        page_rows, total_count, next_cursor, has_more = paginate_semantic_rows(
            rows, cursor=cursor, limit=limit
        )
        return {
            "schema_version": "waterlooworks-job-page.v1",
            "items": [
                decode_waterlooworks_job(row, include_description=include_description)
                for row in page_rows
            ],
            "total_count": total_count,
            "last_updated_at": last_updated_at,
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
