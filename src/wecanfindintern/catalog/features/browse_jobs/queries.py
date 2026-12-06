"""Read-optimized SQLite + FTS5 queries used by the public data API."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from wecanfindintern.catalog.cache import (
    get_cached_facets,
    invalidate_facets_cache,
    set_cached_facets,
)
from wecanfindintern.catalog.models import (
    FacetCount,
    JobDetail,
    JobFacetsResponse,
    JobListFilters,
    JobPage,
    JobSourceResponse,
    decode_cursor,
    encode_cursor,
)
from wecanfindintern.catalog.projection import JOB_SELECT, job_list_item
from wecanfindintern.db.helpers import (
    build_fts5_query,
    build_fuzzy_fts5_query,
    format_date,
    format_dt,
    in_clause,
    paginate_semantic_rows,
    parse_dt,
)
from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.domain.classification import normalize_tag
from wecanfindintern.domain.normalization import normalize_company

STALE_AFTER_DAYS = 30
# FTS5 bm25() returns negative scores (more negative = better match).
# Negate so higher score = more relevant, then halve jobs older than 30 days.
_SEARCH_RANK_EXPR = (
    "((-bm25(jobs_fts, 10.0, 10.0, 5.0, 5.0, 1.5))"
    " * CASE WHEN j.published_sort_at >= ? THEN 1.0 ELSE 0.5 END)"
)


__all__ = ["JobReadRepository", "invalidate_facets_cache"]


def _combined_filter_values(values: list[str], value: str | None) -> list[str]:
    """Merge plural UI filters with the singular Agent/API compatibility field."""

    return list(dict.fromkeys([*values, *([value] if value else [])]))


class JobReadRepository:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    async def list_jobs(
        self,
        filters: JobListFilters,
        *,
        semantic_ranks: dict[str, float] | None = None,
    ) -> JobPage:
        use_semantic = semantic_ranks is not None
        if use_semantic and not semantic_ranks:
            return JobPage(
                items=[],
                total_count=0,
                last_updated_at=None,
                next_cursor=None,
                has_more=False,
            )

        fts_query = (
            build_fts5_query(filters.query)
            if (filters.query and not use_semantic)
            else ""
        )
        if filters.query and not use_semantic and not fts_query:
            return JobPage(
                items=[],
                total_count=0,
                last_updated_at=None,
                next_cursor=None,
                has_more=False,
            )

        use_fts = bool(fts_query)
        from_clause = (
            "FROM jobs_fts JOIN jobs j ON j.id = jobs_fts.rowid"
            if use_fts
            else "FROM jobs j"
        )
        filter_predicates: list[str] = ["1 = 1"]
        filter_parameters: list[Any] = []

        if use_fts:
            filter_predicates.append("jobs_fts MATCH ?")
            filter_parameters.append(fts_query)
        elif use_semantic and semantic_ranks:
            clause, params = in_clause(list(semantic_ranks.keys()))
            filter_predicates.append(f"j.job_id IN {clause}")
            filter_parameters.extend(params)

        if filters.location:
            filter_predicates.append(
                "lower(coalesce(j.location_text,'') || ' ' || coalesce(j.city,'') || ' ' "
                "|| coalesce(j.region_code,'') || ' ' || coalesce(j.country_code,'')) LIKE ?"
            )
            filter_parameters.append(f"%{filters.location.lower()}%")

        countries = _combined_filter_values(filters.countries, filters.country)
        if countries:
            clause, params = in_clause(countries)
            filter_predicates.append(f"j.country_code IN {clause}")
            filter_parameters.extend(params)

        regions = _combined_filter_values(filters.regions, filters.region)
        if regions:
            composite_regions = [value for value in regions if "," in value]
            region_codes = [value for value in regions if "," not in value]
            if composite_regions and region_codes:
                c1, p1 = in_clause(composite_regions)
                c2, p2 = in_clause(region_codes)
                filter_predicates.append(
                    f"((j.region_code || ',' || j.country_code) IN {c1} OR j.region_code IN {c2})"
                )
                filter_parameters.extend([*p1, *p2])
            elif composite_regions:
                c1, p1 = in_clause(composite_regions)
                filter_predicates.append(f"(j.region_code || ',' || j.country_code) IN {c1}")
                filter_parameters.extend(p1)
            else:
                c2, p2 = in_clause(region_codes)
                filter_predicates.append(f"j.region_code IN {c2}")
                filter_parameters.extend(p2)

        cities = _combined_filter_values(filters.cities, filters.city)
        if cities:
            clause, params = in_clause([value.lower() for value in cities])
            filter_predicates.append(f"lower(j.city) IN {clause}")
            filter_parameters.extend(params)

        if filters.company:
            filter_predicates.append("j.company_normalized = ?")
            filter_parameters.append(normalize_company(filters.company))

        work_modes = _combined_filter_values(filters.work_modes, filters.work_mode)
        if work_modes:
            clause, params = in_clause(work_modes)
            filter_predicates.append(f"j.work_mode IN {clause}")
            filter_parameters.extend(params)

        categories = _combined_filter_values(filters.categories, filters.category)
        if categories:
            clause, params = in_clause(categories)
            filter_predicates.append(f"j.job_category IN {clause}")
            filter_parameters.extend(params)

        if filters.subcategory:
            filter_predicates.append(
                "EXISTS (SELECT 1 FROM job_subcategories jsc "
                "WHERE jsc.job_id = j.id AND jsc.subcategory = ?)"
            )
            filter_parameters.append(filters.subcategory)

        skills = _combined_filter_values(filters.skills, filters.skill)
        if skills:
            norm_skills = [normalize_tag(value) for value in skills]
            clause, params = in_clause(norm_skills)
            filter_predicates.append(
                f"EXISTS (SELECT 1 FROM job_skill_tags jst "
                f"WHERE jst.job_id = j.id AND jst.tag IN {clause})"
            )
            filter_parameters.extend(params)

        if filters.recruiting_terms:
            term_clauses: list[str] = []
            for term in filters.recruiting_terms:
                parts = term.strip().split()
                if len(parts) == 2 and parts[1].isdigit():
                    term_clauses.append("(j.recruiting_season = ? AND j.recruiting_year = ?)")
                    filter_parameters.extend([parts[0].lower(), int(parts[1])])
            if term_clauses:
                filter_predicates.append("(" + " OR ".join(term_clauses) + ")")
            else:
                filter_predicates.append("1 = 0")

        if filters.season:
            filter_predicates.append("j.recruiting_season = ?")
            filter_parameters.append(filters.season)
        if filters.recruiting_year:
            filter_predicates.append("j.recruiting_year = ?")
            filter_parameters.append(filters.recruiting_year)
        if filters.has_recruiting_term is True:
            filter_predicates.append("j.recruiting_season IS NOT NULL")
        elif filters.has_recruiting_term is False:
            filter_predicates.append("j.recruiting_season IS NULL")

        if filters.posted_after:
            filter_predicates.append("j.date_posted >= ?")
            filter_parameters.append(format_date(filters.posted_after))

        if filters.hourly_salary_min is not None:
            filter_predicates.append("coalesce(j.salary_max, j.salary_min) >= ?")
            filter_parameters.append(float(filters.hourly_salary_min))
        if filters.hourly_salary_max is not None:
            filter_predicates.append("coalesce(j.salary_min, j.salary_max) <= ?")
            filter_parameters.append(float(filters.hourly_salary_max))
        if filters.has_salary is True:
            filter_predicates.append("coalesce(j.salary_min, j.salary_max) IS NOT NULL")
        elif filters.has_salary is False:
            filter_predicates.append("j.salary_min IS NULL AND j.salary_max IS NULL")

        if filters.source:
            filter_predicates.append(
                "EXISTS (SELECT 1 FROM job_sources js WHERE js.job_id = j.id AND js.source = ?)"
            )
            filter_parameters.append(filters.source)

        if use_semantic and semantic_ranks is not None:
            return await self._list_semantic_jobs(
                filters=filters,
                semantic_ranks=semantic_ranks,
                filter_predicates=filter_predicates,
                filter_parameters=filter_parameters,
            )

        total_count_sql = f"""
            SELECT count(*) AS total,
                   (SELECT synced_at FROM public_job_sync WHERE singleton = 1) AS last_updated_at
            {from_clause}
            WHERE {" AND ".join(filter_predicates)}
        """

        effective_sort = (
            "relevance"
            if filters.sort_by_relevance and filters.sort == "newest"
            else filters.sort
        )
        relevance_sort = bool(use_fts and effective_sort == "relevance")
        salary_sort = effective_sort == "salary_desc"
        salary_sort_expr = "coalesce(j.salary_max, j.salary_min, -1.0)"
        stale_cutoff = format_dt(datetime.now(UTC) - timedelta(days=STALE_AFTER_DAYS))
        rank_select = "NULL AS search_rank"
        rank_parameters: list[Any] = []
        if relevance_sort:
            rank_select = f"{_SEARCH_RANK_EXPR} AS search_rank"
            rank_parameters.append(stale_cutoff)
        elif salary_sort:
            rank_select = f"{salary_sort_expr} AS salary_sort_val"

        select_predicates = list(filter_predicates)
        select_parameters = [*rank_parameters, *filter_parameters]

        if filters.cursor:
            cursor_time, cursor_id, cursor_relevance, cursor_salary = decode_cursor(filters.cursor)
            cursor_time_str = format_dt(cursor_time)
            if relevance_sort:
                if cursor_relevance is None:
                    raise ValueError("A relevance cursor is required for ranked search")
                select_predicates.append(
                    f"({_SEARCH_RANK_EXPR}, j.published_sort_at, j.id) < (?, ?, ?)"
                )
                select_parameters.extend(
                    (stale_cutoff, cursor_relevance, cursor_time_str, cursor_id)
                )
            elif salary_sort:
                if cursor_salary is None:
                    raise ValueError("A salary cursor is required for salary-sorted search")
                select_predicates.append(
                    f"({salary_sort_expr}, j.published_sort_at, j.id) < (?, ?, ?)"
                )
                select_parameters.extend((cursor_salary, cursor_time_str, cursor_id))
            else:
                select_predicates.append("(j.published_sort_at, j.id) < (?, ?)")
                select_parameters.extend((cursor_time_str, cursor_id))

        select_parameters.append(filters.limit + 1)
        order_by = (
            "search_rank DESC, j.published_sort_at DESC, j.id DESC"
            if relevance_sort
            else (
                "salary_sort_val DESC, j.published_sort_at DESC, j.id DESC"
                if salary_sort
                else "j.published_sort_at DESC, j.id DESC"
            )
        )
        sql = f"""
            SELECT {JOB_SELECT}, {rank_select}
            {from_clause}
            WHERE {" AND ".join(select_predicates)}
            ORDER BY {order_by}
            LIMIT ?
        """

        def _read(conn: sqlite3.Connection) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
            count_row = conn.execute(total_count_sql, filter_parameters).fetchone()
            rows = conn.execute(sql, select_parameters).fetchall()
            if (
                use_fts
                and filters.query
                and (not count_row or int(count_row["total"]) == 0)
            ):
                fuzzy_query = build_fuzzy_fts5_query(conn, "jobs_fts_vocab", filters.query)
                if fuzzy_query and fuzzy_query != fts_query:
                    fuzzy_filter_params = [fuzzy_query, *filter_parameters[1:]]
                    tail = select_parameters[len(rank_parameters) + 1 :]
                    fuzzy_select_params = [*rank_parameters, fuzzy_query, *tail]
                    count_row = conn.execute(total_count_sql, fuzzy_filter_params).fetchone()
                    rows = conn.execute(sql, fuzzy_select_params).fetchall()
            return count_row, rows

        total_count_row, rows = await self.store.read(_read)
        total_count = int(total_count_row["total"]) if total_count_row else 0
        last_updated_at = (
            parse_dt(total_count_row["last_updated_at"]) if total_count_row else None
        )

        has_more = len(rows) > filters.limit
        page_rows = rows[: filters.limit]
        items = [job_list_item(row) for row in page_rows]
        next_cursor = None
        if has_more and page_rows:
            last = page_rows[-1]
            next_cursor = encode_cursor(
                parse_dt(last["published_sort_at"]),
                int(last["internal_id"]),
                relevance=(float(last["search_rank"]) if relevance_sort else None),
                salary=(float(last["salary_sort_val"]) if salary_sort else None),
            )
        return JobPage(
            items=items,
            total_count=total_count,
            last_updated_at=last_updated_at,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def _list_semantic_jobs(
        self,
        *,
        filters: JobListFilters,
        semantic_ranks: dict[str, float],
        filter_predicates: list[str],
        filter_parameters: list[Any],
    ) -> JobPage:
        """Return semantically recalled jobs filtered by all structured predicates."""

        sql = f"""
            SELECT {JOB_SELECT},
                   (SELECT synced_at FROM public_job_sync WHERE singleton = 1) AS last_updated_at
            FROM jobs j
            WHERE {" AND ".join(filter_predicates)}
        """

        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(sql, filter_parameters).fetchall()

        rows = await self.store.read(_read)
        last_updated_at = parse_dt(rows[0]["last_updated_at"]) if rows else None

        if filters.sort == "salary_desc":
            rows.sort(
                key=lambda r: (
                    float(
                        r["salary_max"]
                        if r["salary_max"] is not None
                        else (r["salary_min"] if r["salary_min"] is not None else -1.0)
                    ),
                    semantic_ranks.get(str(r["job_id"]), 0.0),
                    str(r["published_sort_at"]),
                ),
                reverse=True,
            )
        else:
            rows.sort(
                key=lambda r: (
                    semantic_ranks.get(str(r["job_id"]), 0.0),
                    str(r["published_sort_at"]),
                ),
                reverse=True,
            )

        page_rows, total_count, next_cursor, has_more = paginate_semantic_rows(
            rows, cursor=filters.cursor, limit=filters.limit
        )
        return JobPage(
            items=[job_list_item(row) for row in page_rows],
            total_count=total_count,
            last_updated_at=last_updated_at,
            next_cursor=next_cursor,
            has_more=has_more,
        )

    async def jobs_library_version(self) -> str:
        """Cheap fingerprint of the job library for cache keys."""

        def _read(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute(
                "SELECT count(*) AS total, coalesce(max(updated_at), '') AS newest FROM jobs;"
            ).fetchone()

        row = await self.store.read(_read)
        return f"{int(row['total']) if row else 0}:{row['newest'] if row else ''}"

    async def list_jobs_for_recommendation(
        self,
        *,
        skills: list[str],
        exclude_public_ids: list[UUID],
        target_roles: list[str] | None = None,
        locations: list[str] | None = None,
        work_modes: list[str] | None = None,
        limit: int = 120,
    ) -> list[dict[str, Any]]:
        """Recall recommendation candidates in one query."""

        predicates = ["1 = 1"]
        parameters: list[Any] = []
        if exclude_public_ids:
            clause, params = in_clause([str(value) for value in exclude_public_ids])
            predicates.append(f"j.job_id NOT IN {clause}")
            parameters.extend(params)
        if target_roles:
            role_clauses = ["lower(j.title) LIKE ?" for _ in target_roles]
            predicates.append("(" + " OR ".join(role_clauses) + ")")
            parameters.extend(f"%{value.lower()}%" for value in target_roles)
        if locations:
            loc_clauses = ["lower(coalesce(j.location_text,'')) LIKE ?" for _ in locations]
            predicates.append("(" + " OR ".join(loc_clauses) + ")")
            parameters.extend(f"%{value.lower()}%" for value in locations)
        if work_modes:
            clause, params = in_clause(work_modes)
            predicates.append(f"j.work_mode IN {clause}")
            parameters.extend(params)

        normalized_tags = sorted({normalize_tag(skill) for skill in skills if skill})
        fts_query = build_fts5_query(" OR ".join(skills[:20]), default_operator="OR")
        if normalized_tags and fts_query:
            clause, params = in_clause(normalized_tags)
            predicates.append(
                f"(EXISTS (SELECT 1 FROM job_skill_tags jst "
                f"WHERE jst.job_id = j.id AND jst.tag IN {clause}) "
                f"OR j.id IN (SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH ?))"
            )
            parameters.extend([*params, fts_query])
        elif normalized_tags:
            clause, params = in_clause(normalized_tags)
            predicates.append(
                f"EXISTS (SELECT 1 FROM job_skill_tags jst "
                f"WHERE jst.job_id = j.id AND jst.tag IN {clause})"
            )
            parameters.extend(params)
        elif fts_query:
            predicates.append("j.id IN (SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH ?)")
            parameters.append(fts_query)

        parameters.append(limit)
        sql = f"""
            SELECT {JOB_SELECT},
                   substr(j.description, 1, 4000) AS description_excerpt,
                   (
                       SELECT coalesce(js.direct_url, js.source_url)
                       FROM job_sources js
                       WHERE js.job_id = j.id
                       ORDER BY js.id
                       LIMIT 1
                   ) AS application_url
            FROM jobs j
            WHERE {" AND ".join(predicates)}
            ORDER BY j.published_sort_at DESC, j.id DESC
            LIMIT ?
        """

        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(sql, parameters).fetchall()

        rows = await self.store.read(_read)
        return [
            {
                "item": job_list_item(row),
                "description": row["description_excerpt"],
                "url": row["application_url"],
            }
            for row in rows
        ]

    async def get_job(self, job_id: UUID) -> JobDetail | None:
        sql = f"SELECT {JOB_SELECT}, j.description FROM jobs j WHERE j.job_id = ?;"

        def _read(conn: sqlite3.Connection) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
            row = conn.execute(sql, (str(job_id),)).fetchone()
            if row is None:
                return None, []
            source_rows = conn.execute(
                """SELECT source, source_job_id, source_url, direct_url
                FROM job_sources
                WHERE job_id = ?
                ORDER BY id;""",
                (row["internal_id"],),
            ).fetchall()
            return row, source_rows

        row, source_rows = await self.store.read(_read)
        if row is None:
            return None
        base = job_list_item(row).model_dump(exclude={"schema_version"})
        return JobDetail(
            **base,
            description=row["description"],
            sources=[
                JobSourceResponse(
                    source=item["source"],
                    source_job_id=item["source_job_id"],
                    url=item["source_url"],
                    direct_url=item["direct_url"],
                )
                for item in source_rows
            ],
        )

    async def geo_distribution(self) -> list[dict[str, Any]]:
        """Job counts per U.S. state and Canadian province."""

        def _read(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                """SELECT country_code, region_code, count(*) AS job_count
                FROM jobs
                WHERE country_code IN ('US', 'CA') AND region_code IS NOT NULL
                GROUP BY country_code, region_code
                ORDER BY job_count DESC;"""
            ).fetchall()

        rows = await self.store.read(_read)
        return [
            {
                "country": row["country_code"],
                "region_code": row["region_code"],
                "count": int(row["job_count"]),
            }
            for row in rows
        ]

    async def job_facets(
        self,
        *,
        countries: list[str] | None = None,
        regions: list[str] | None = None,
    ) -> JobFacetsResponse:
        norm_countries = list(
            dict.fromkeys(v.strip().upper() for v in (countries or []) if v.strip())
        )
        norm_regions = list(
            dict.fromkeys(v.strip().upper() for v in (regions or []) if v.strip())
        )
        scoped = bool(norm_countries or norm_regions)
        cached = get_cached_facets()
        if not scoped and cached is not None:
            return cached

        def _read_scoped(conn: sqlite3.Connection) -> dict[str, Any]:
            region_where = ["region_code IS NOT NULL", "country_code IS NOT NULL"]
            region_params: list[Any] = []
            if norm_countries:
                c_clause, c_params = in_clause(norm_countries)
                region_where.append(f"country_code IN {c_clause}")
                region_params.extend(c_params)

            city_where = ["city IS NOT NULL"]
            city_params: list[Any] = []
            if norm_countries:
                c_clause, c_params = in_clause(norm_countries)
                city_where.append(f"country_code IN {c_clause}")
                city_params.extend(c_params)
            if norm_regions:
                composite = [v for v in norm_regions if "," in v]
                codes = [v for v in norm_regions if "," not in v]
                if composite and codes:
                    c1, p1 = in_clause(composite)
                    c2, p2 = in_clause(codes)
                    city_where.append(
                        f"((region_code || ',' || country_code) IN {c1} OR region_code IN {c2})"
                    )
                    city_params.extend([*p1, *p2])
                elif composite:
                    c1, p1 = in_clause(composite)
                    city_where.append(f"(region_code || ',' || country_code) IN {c1}")
                    city_params.extend(p1)
                else:
                    c2, p2 = in_clause(codes)
                    city_where.append(f"region_code IN {c2}")
                    city_params.extend(p2)

            return {
                "regions": conn.execute(
                    f"SELECT (region_code || ',' || country_code) AS value, count(*) AS count "
                    f"FROM jobs WHERE {' AND '.join(region_where)} "
                    f"GROUP BY region_code, country_code ORDER BY count DESC, value;",
                    region_params,
                ).fetchall(),
                "cities": conn.execute(
                    f"SELECT city AS value, count(*) AS count FROM jobs "
                    f"WHERE {' AND '.join(city_where)} "
                    f"GROUP BY city ORDER BY count DESC, city LIMIT 200;",
                    city_params,
                ).fetchall(),
            }

        if scoped:
            base = cached if cached is not None else await self.job_facets()
            scoped_data = await self.store.read(_read_scoped)
            return base.model_copy(
                update={
                    "regions": [FacetCount.model_validate(item) for item in scoped_data["regions"]],
                    "cities": [FacetCount.model_validate(item) for item in scoped_data["cities"]],
                }
            )

        def _read(conn: sqlite3.Connection) -> dict[str, Any]:
            sync_row = conn.execute(
                "SELECT synced_at FROM public_job_sync WHERE singleton = 1;"
            ).fetchone()
            return {
                "last_updated_at": parse_dt(sync_row["synced_at"]) if sync_row else None,
                "job_categories": conn.execute(
                    "SELECT job_category AS value, count(*) AS count FROM jobs "
                    "GROUP BY job_category ORDER BY job_category;"
                ).fetchall(),
                "work_modes": conn.execute(
                    "SELECT work_mode AS value, count(*) AS count FROM jobs "
                    "GROUP BY work_mode ORDER BY work_mode;"
                ).fetchall(),
                "skills": conn.execute(
                    "SELECT tag AS value, count(*) AS count FROM job_skill_tags "
                    "GROUP BY tag ORDER BY count DESC, tag LIMIT 100;"
                ).fetchall(),
                "countries": conn.execute(
                    "SELECT country_code AS value, count(*) AS count FROM jobs "
                    "WHERE country_code IS NOT NULL GROUP BY country_code "
                    "ORDER BY count DESC, country_code;"
                ).fetchall(),
                "regions": conn.execute(
                    "SELECT (region_code || ',' || country_code) AS value, count(*) AS count "
                    "FROM jobs WHERE region_code IS NOT NULL AND country_code IS NOT NULL "
                    "GROUP BY region_code, country_code ORDER BY count DESC, value;"
                ).fetchall(),
                "cities": conn.execute(
                    "SELECT city AS value, count(*) AS count FROM jobs "
                    "WHERE city IS NOT NULL GROUP BY city ORDER BY count DESC, city LIMIT 200;"
                ).fetchall(),
                "companies": conn.execute(
                    "SELECT company_name AS value, count(*) AS count FROM jobs "
                    "WHERE company_name IS NOT NULL GROUP BY company_name "
                    "ORDER BY count DESC, company_name LIMIT 100;"
                ).fetchall(),
                "recruiting_terms": [
                    {
                        "value": f"{r['recruiting_season'].title()} {r['recruiting_year']}",
                        "count": r["count"],
                    }
                    for r in conn.execute(
                        "SELECT recruiting_season, recruiting_year, count(*) AS count "
                        "FROM jobs "
                        "WHERE recruiting_season IS NOT NULL AND recruiting_year IS NOT NULL "
                        "GROUP BY recruiting_season, recruiting_year "
                        "ORDER BY count DESC, recruiting_season, recruiting_year;"
                    ).fetchall()
                ],
                "recruiting_seasons": conn.execute(
                    "SELECT recruiting_season AS value, count(*) AS count FROM jobs "
                    "WHERE recruiting_season IS NOT NULL GROUP BY recruiting_season "
                    "ORDER BY count DESC, recruiting_season;"
                ).fetchall(),
            }

        data = await self.store.read(_read)
        response = JobFacetsResponse(
            last_updated_at=data["last_updated_at"],
            **{
                key: [FacetCount.model_validate(item) for item in data[key]]
                for key in (
                    "job_categories",
                    "work_modes",
                    "skills",
                    "countries",
                    "regions",
                    "cities",
                    "companies",
                    "recruiting_terms",
                    "recruiting_seasons",
                )
            },
        )
        set_cached_facets(response)
        return response
