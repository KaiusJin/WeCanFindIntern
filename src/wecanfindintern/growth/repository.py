"""SQLite persistence for gap reports, growth plans, tasks, and weekly check-ins."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.growth.models import (
    GapItem,
    GapReport,
    GrowthPlan,
    GrowthPlanDetail,
    MatrixRow,
    PlanCheckin,
    PlanTask,
    PlanTaskDraft,
)


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _report_from_row(row: dict[str, Any]) -> GapReport:
    return GapReport(
        id=row["id"],
        target_kind=row["target_kind"],
        target=_loads(row["target"], {}),
        job_refs=_loads(row["job_refs"], []),
        requirement_matrix=[
            MatrixRow.model_validate(r) for r in _loads(row["requirement_matrix"], [])
        ],
        gaps=[GapItem.model_validate(g) for g in _loads(row["gaps"], [])],
        readiness=float(row["readiness"]),
        wiki_version=int(row["wiki_version"]),
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _plan_from_row(row: dict[str, Any]) -> GrowthPlan:
    return GrowthPlan(
        id=row["id"],
        gap_report_id=row["gap_report_id"],
        title=row["title"],
        status=row["status"],
        hours_per_week=float(row["hours_per_week"]),
        start_date=row["start_date"],
        end_date=row["end_date"],
        cadence=row["cadence"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def _task_from_row(row: dict[str, Any]) -> PlanTask:
    return PlanTask(
        id=row["id"],
        plan_id=row["plan_id"],
        gap_keys=_loads(row["gap_keys"], []),
        week_index=int(row["week_index"]),
        due_date=row["due_date"],
        title=row["title"],
        detail=row["detail"] or "",
        deliverable=row["deliverable"] or "",
        est_hours=float(row["est_hours"]),
        status=row["status"],
        completed_at=datetime.fromisoformat(row["completed_at"]) if row["completed_at"] else None,
        note=row["note"] or "",
        sort_order=int(row["sort_order"]),
    )


def _checkin_from_row(row: dict[str, Any]) -> PlanCheckin:
    return PlanCheckin(
        id=row["id"],
        plan_id=row["plan_id"],
        week_index=int(row["week_index"]),
        status=row["status"],
        summary=row["summary"] or "",
        adjustments=_loads(row["adjustments"], {}),
        created_at=datetime.fromisoformat(row["created_at"]),
        completed_at=datetime.fromisoformat(row["completed_at"]) if row["completed_at"] else None,
    )


class GrowthRepository:
    def __init__(self, store: SqliteStore) -> None:
        self._store = store

    # ------------------------------------------------------------------ gap reports

    async def save_gap_report(
        self,
        *,
        target_kind: str,
        target: dict[str, Any],
        job_refs: list[dict[str, Any]],
        requirement_matrix: list[MatrixRow],
        gaps: list[GapItem],
        readiness: float,
        wiki_version: int = 0,
    ) -> GapReport:
        report_id = str(uuid4())
        now = _utc_now_iso()

        def _write(conn: sqlite3.Connection) -> dict[str, Any]:
            conn.execute(
                """
                INSERT INTO gap_reports (
                    id, target_kind, target, job_refs, requirement_matrix,
                    gaps, readiness, wiki_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report_id,
                    target_kind,
                    json.dumps(target, ensure_ascii=False),
                    json.dumps(job_refs, ensure_ascii=False),
                    json.dumps(
                        [r.model_dump(mode="json") for r in requirement_matrix], ensure_ascii=False
                    ),
                    json.dumps([g.model_dump(mode="json") for g in gaps], ensure_ascii=False),
                    readiness,
                    wiki_version,
                    now,
                ),
            )
            return conn.execute("SELECT * FROM gap_reports WHERE id = ?", (report_id,)).fetchone()

        return _report_from_row(await self._store.write(_write))

    async def list_gap_reports(self, *, limit: int = 30) -> list[GapReport]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            return conn.execute(
                "SELECT * FROM gap_reports ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()

        return [_report_from_row(row) for row in await self._store.read(_query)]

    async def get_gap_report(self, report_id: str) -> GapReport | None:
        def _query(conn: sqlite3.Connection) -> dict[str, Any] | None:
            return conn.execute("SELECT * FROM gap_reports WHERE id = ?", (report_id,)).fetchone()

        row = await self._store.read(_query)
        return _report_from_row(row) if row else None

    # ------------------------------------------------------------------ plans & tasks

    async def save_plan(
        self,
        *,
        gap_report_id: str | None,
        title: str,
        hours_per_week: float,
        start_date: str,
        end_date: str,
        tasks: list[PlanTaskDraft],
        cadence: str = "weekly",
    ) -> GrowthPlanDetail:
        plan_id = str(uuid4())
        now = _utc_now_iso()

        def _write(conn: sqlite3.Connection) -> tuple[dict[str, Any], list[dict[str, Any]]]:
            conn.execute(
                """
                INSERT INTO growth_plans (
                    id, gap_report_id, title, status, hours_per_week,
                    start_date, end_date, cadence, created_at, updated_at
                ) VALUES (?, ?, ?, 'active', ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan_id,
                    gap_report_id,
                    title,
                    hours_per_week,
                    start_date,
                    end_date,
                    cadence,
                    now,
                    now,
                ),
            )
            for idx, task in enumerate(tasks):
                conn.execute(
                    """
                    INSERT INTO plan_tasks (
                        id, plan_id, gap_keys, week_index, due_date, title,
                        detail, deliverable, est_hours, status, note, sort_order
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'todo', '', ?)
                    """,
                    (
                        str(uuid4()),
                        plan_id,
                        json.dumps(task.gap_keys, ensure_ascii=False),
                        task.week_index,
                        task.due_date,
                        task.title,
                        task.detail,
                        task.deliverable,
                        task.est_hours,
                        idx,
                    ),
                )
            plan_row = conn.execute(
                "SELECT * FROM growth_plans WHERE id = ?", (plan_id,)
            ).fetchone()
            task_rows = conn.execute(
                "SELECT * FROM plan_tasks WHERE plan_id = ? "
                "ORDER BY week_index ASC, sort_order ASC",
                (plan_id,),
            ).fetchall()
            return plan_row, task_rows

        plan_row, task_rows = await self._store.write(_write)
        plan = _plan_from_row(plan_row)
        return GrowthPlanDetail(**plan.model_dump(), tasks=[_task_from_row(r) for r in task_rows])

    async def list_plans(self, *, status: str | None = None) -> list[GrowthPlan]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            if status:
                return conn.execute(
                    "SELECT * FROM growth_plans WHERE status = ? ORDER BY updated_at DESC",
                    (status,),
                ).fetchall()
            return conn.execute("SELECT * FROM growth_plans ORDER BY updated_at DESC").fetchall()

        return [_plan_from_row(row) for row in await self._store.read(_query)]

    async def get_plan(self, plan_id: str) -> GrowthPlanDetail | None:
        def _query(conn: sqlite3.Connection) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
            plan_row = conn.execute(
                "SELECT * FROM growth_plans WHERE id = ?", (plan_id,)
            ).fetchone()
            if plan_row is None:
                return None, []
            task_rows = conn.execute(
                "SELECT * FROM plan_tasks WHERE plan_id = ? "
                "ORDER BY week_index ASC, sort_order ASC",
                (plan_id,),
            ).fetchall()
            return plan_row, task_rows

        plan_row, task_rows = await self._store.read(_query)
        if plan_row is None:
            return None
        plan = _plan_from_row(plan_row)
        return GrowthPlanDetail(**plan.model_dump(), tasks=[_task_from_row(r) for r in task_rows])

    async def update_task(
        self, task_id: str, *, status: str | None = None, note: str | None = None
    ) -> PlanTask | None:
        now = _utc_now_iso()

        def _write(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute("SELECT * FROM plan_tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None:
                return None
            new_status = status if status is not None else row["status"]
            new_note = note if note is not None else row["note"]
            completed_at = (
                now if new_status == "done" and row["status"] != "done" else row["completed_at"]
            )
            conn.execute(
                "UPDATE plan_tasks SET status = ?, note = ?, completed_at = ? WHERE id = ?",
                (new_status, new_note, completed_at, task_id),
            )
            conn.execute(
                "UPDATE growth_plans SET updated_at = ? WHERE id = ?", (now, row["plan_id"])
            )
            return conn.execute("SELECT * FROM plan_tasks WHERE id = ?", (task_id,)).fetchone()

        updated = await self._store.write(_write)
        return _task_from_row(updated) if updated else None

    async def replace_remaining_tasks(
        self, plan_id: str, *, from_week: int, new_tasks: list[PlanTaskDraft]
    ) -> list[PlanTask]:
        now = _utc_now_iso()

        def _write(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            conn.execute(
                "DELETE FROM plan_tasks WHERE plan_id = ? AND week_index >= ? AND status != 'done'",
                (plan_id, from_week),
            )
            for idx, task in enumerate(new_tasks):
                conn.execute(
                    """
                    INSERT INTO plan_tasks (
                        id, plan_id, gap_keys, week_index, due_date, title,
                        detail, deliverable, est_hours, status, note, sort_order
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'todo', '', ?)
                    """,
                    (
                        str(uuid4()),
                        plan_id,
                        json.dumps(task.gap_keys, ensure_ascii=False),
                        task.week_index,
                        task.due_date,
                        task.title,
                        task.detail,
                        task.deliverable,
                        task.est_hours,
                        idx,
                    ),
                )
            conn.execute("UPDATE growth_plans SET updated_at = ? WHERE id = ?", (now, plan_id))
            return conn.execute(
                "SELECT * FROM plan_tasks WHERE plan_id = ? "
                "ORDER BY week_index ASC, sort_order ASC",
                (plan_id,),
            ).fetchall()

        return [_task_from_row(r) for r in await self._store.write(_write)]

    # ------------------------------------------------------------------ checkins

    async def list_checkins(
        self, *, status: str | None = None, plan_id: str | None = None
    ) -> list[PlanCheckin]:
        def _query(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            clauses: list[str] = []
            params: list[Any] = []
            if status:
                clauses.append("status = ?")
                params.append(status)
            if plan_id:
                clauses.append("plan_id = ?")
                params.append(plan_id)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            return conn.execute(
                f"SELECT * FROM plan_checkins {where} ORDER BY created_at DESC", params
            ).fetchall()

        return [_checkin_from_row(r) for r in await self._store.read(_query)]

    async def create_checkin(
        self,
        *,
        plan_id: str,
        week_index: int,
        status: str = "due",
        summary: str = "",
        adjustments: dict[str, Any] | None = None,
    ) -> PlanCheckin:
        cid = str(uuid4())
        now = _utc_now_iso()
        completed_at = now if status == "done" else None

        def _write(conn: sqlite3.Connection) -> dict[str, Any]:
            conn.execute(
                """
                INSERT INTO plan_checkins (
                    id, plan_id, week_index, status, summary, adjustments, created_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid,
                    plan_id,
                    week_index,
                    status,
                    summary,
                    json.dumps(adjustments or {}, ensure_ascii=False),
                    now,
                    completed_at,
                ),
            )
            return conn.execute("SELECT * FROM plan_checkins WHERE id = ?", (cid,)).fetchone()

        return _checkin_from_row(await self._store.write(_write))

    async def complete_checkin(
        self,
        checkin_id: str,
        *,
        summary: str,
        adjustments: dict[str, Any],
    ) -> PlanCheckin | None:
        now = _utc_now_iso()

        def _write(conn: sqlite3.Connection) -> dict[str, Any] | None:
            conn.execute(
                "UPDATE plan_checkins SET status = 'done', summary = ?, adjustments = ?, "
                "completed_at = ? WHERE id = ?",
                (summary, json.dumps(adjustments, ensure_ascii=False), now, checkin_id),
            )
            return conn.execute(
                "SELECT * FROM plan_checkins WHERE id = ?", (checkin_id,)
            ).fetchone()

        row = await self._store.write(_write)
        return _checkin_from_row(row) if row else None

    async def ensure_due_checkins(self, *, today: date | None = None) -> int:
        """Create a 'due' check-in for any active plan that has completed at least one week."""

        ref = today or date.today()
        plans = await self.list_plans(status="active")
        created = 0
        for plan in plans:
            try:
                start = date.fromisoformat(plan.start_date)
            except ValueError:
                continue
            elapsed_weeks = (ref - start).days // 7
            if elapsed_weeks < 1:
                continue
            existing = await self.list_checkins(plan_id=plan.id)
            if not any(c.week_index == elapsed_weeks for c in existing):
                await self.create_checkin(plan_id=plan.id, week_index=elapsed_weeks, status="due")
                created += 1
        return created
