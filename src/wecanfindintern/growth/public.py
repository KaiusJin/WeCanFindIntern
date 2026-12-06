"""Public facade for the Growth bounded context."""

from __future__ import annotations

from datetime import date

from wecanfindintern.db.sqlite import SqliteStore
from wecanfindintern.growth.domain.planner import select_today_tasks
from wecanfindintern.growth.models import (
    GapReport,
    GrowthPlan,
    GrowthPlanDetail,
    PlanCheckin,
    PlanTask,
    TodayTasksResponse,
)
from wecanfindintern.growth.repository import GrowthRepository
from wecanfindintern.knowledge.models import ClaimDraft
from wecanfindintern.knowledge.public import KnowledgeFacade


class GrowthFacade:
    def __init__(self, store: SqliteStore, *, knowledge: KnowledgeFacade | None = None) -> None:
        self.repo = GrowthRepository(store)
        self._knowledge = knowledge

    async def list_gap_reports(self, *, limit: int = 30) -> list[GapReport]:
        return await self.repo.list_gap_reports(limit=limit)

    async def get_gap_report(self, report_id: str) -> GapReport | None:
        return await self.repo.get_gap_report(report_id)

    async def list_plans(self, *, status: str | None = None) -> list[GrowthPlan]:
        return await self.repo.list_plans(status=status)

    async def get_plan(self, plan_id: str) -> GrowthPlanDetail | None:
        return await self.repo.get_plan(plan_id)

    async def list_checkins(
        self, *, status: str | None = None, plan_id: str | None = None
    ) -> list[PlanCheckin]:
        return await self.repo.list_checkins(status=status, plan_id=plan_id)

    async def ensure_due_checkins(self) -> int:
        return await self.repo.ensure_due_checkins()

    async def get_today_tasks(self, *, today: date | None = None) -> TodayTasksResponse:
        ref = today or date.today()
        active_plans = await self.repo.list_plans(status="active")
        all_tasks: list[PlanTask] = []
        severity_map: dict[str, float] = {}
        current_week = 1

        for plan in active_plans:
            detail = await self.repo.get_plan(plan.id)
            if detail is None:
                continue
            try:
                start = date.fromisoformat(plan.start_date)
                current_week = max(1, ((ref - start).days // 7) + 1)
            except ValueError:
                current_week = 1
            all_tasks.extend(detail.tasks)
            if plan.gap_report_id:
                report = await self.repo.get_gap_report(plan.gap_report_id)
                if report is not None:
                    for gap in report.gaps:
                        severity_map[gap.skill_key] = max(
                            severity_map.get(gap.skill_key, 0.0), gap.severity
                        )

        selected = select_today_tasks(
            all_tasks,
            gap_severity=severity_map,
            today=ref,
            current_week=current_week,
            limit=5,
        )
        due_checkins = await self.repo.list_checkins(status="due")
        return TodayTasksResponse(
            date=ref.isoformat(),
            tasks=selected,
            due_checkins=due_checkins,
        )

    async def update_task(
        self,
        task_id: str,
        *,
        status: str | None = None,
        note: str | None = None,
    ) -> PlanTask | None:
        updated = await self.repo.update_task(task_id, status=status, note=note)
        if (
            updated is not None
            and updated.status == "done"
            and updated.note.strip()
            and self._knowledge is not None
        ):
            drafts = [
                ClaimDraft(
                    kind="skill",
                    subject_key=f"skill:{key}",
                    statement=f"Completed growth task '{updated.title}': {updated.note.strip()}",
                    attributes={"display": key, "level": 2},
                    evidence=updated.note.strip()[:500],
                    confidence=0.85,
                )
                for key in (updated.gap_keys or ["general"])
            ]
            await self._knowledge.add_claims(
                drafts,
                source_type="plan_task",
                source_ref=updated.id,
                force_pending=True,
            )
        return updated
