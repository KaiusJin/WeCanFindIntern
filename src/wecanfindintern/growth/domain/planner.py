"""Pure growth plan validation, deterministic trimming, and daily task selection (§4.4–4.5)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from wecanfindintern.growth.models import GapItem, PlanTask, PlanTaskDraft


def validate_plan_tasks(
    tasks: list[PlanTaskDraft],
    gaps: list[GapItem],
    *,
    hours_per_week: float,
    start_date: str,
    end_date: str,
) -> list[str]:
    """Validate weekly hour budgets, top-5 gap coverage, and date bounds."""

    errors: list[str] = []
    if not tasks:
        return ["Plan must include at least one task."]

    hours_by_week: dict[int, float] = defaultdict(float)
    covered_keys: set[str] = set()
    budget_cap = hours_per_week * 1.1

    for task in tasks:
        hours_by_week[task.week_index] += task.est_hours
        covered_keys.update(task.gap_keys)
        if task.due_date and (task.due_date < start_date or task.due_date > end_date):
            errors.append(
                f"Task '{task.title}' due_date {task.due_date} "
                f"is outside [{start_date}, {end_date}]."
            )

    for week, total_hours in sorted(hours_by_week.items()):
        if total_hours > budget_cap + 1e-6:
            errors.append(
                f"Week {week} has {total_hours:.1f}h which exceeds budget {budget_cap:.1f}h."
            )

    top_gaps = [g.skill_key for g in gaps if g.severity > 0][:5]
    missing = [k for k in top_gaps if k not in covered_keys]
    if missing:
        errors.append(f"Top gaps not covered by any task: {', '.join(missing)}.")

    return errors


def trim_plan_tasks(
    tasks: list[PlanTaskDraft],
    *,
    hours_per_week: float,
    start_date: str,
    end_date: str,
) -> list[PlanTaskDraft]:
    """Deterministic fallback: clamp dates and drop overflow tasks per week."""

    budget_cap = hours_per_week * 1.1
    kept: list[PlanTaskDraft] = []
    used: dict[int, float] = defaultdict(float)

    for task in tasks:
        due = task.due_date
        if due and due < start_date:
            due = start_date
        elif due and due > end_date:
            due = end_date
        if (
            used[task.week_index] + task.est_hours <= budget_cap + 1e-6
            or used[task.week_index] == 0
        ):
            used[task.week_index] += task.est_hours
            kept.append(task.model_copy(update={"due_date": due}))
    return kept


def select_today_tasks(
    tasks: list[PlanTask],
    *,
    gap_severity: dict[str, float] | None = None,
    today: date | None = None,
    current_week: int = 1,
    limit: int = 5,
) -> list[PlanTask]:
    """Deterministic daily view: due today + overdue + current-week top tasks (max 5)."""

    ref = (today or date.today()).isoformat()
    sev_map = gap_severity or {}

    def _task_priority(task: PlanTask) -> tuple[int, float, int]:
        is_overdue = 0 if (task.due_date and task.due_date < ref) else 1
        is_due_today = 0 if task.due_date == ref else 1
        max_sev = max((sev_map.get(k, 0.0) for k in task.gap_keys), default=0.0)
        return (min(is_overdue, is_due_today), -max_sev, task.sort_order)

    candidates = [
        t
        for t in tasks
        if t.status in {"todo", "doing"}
        and ((t.due_date is not None and t.due_date <= ref) or t.week_index <= current_week)
    ]
    candidates.sort(key=_task_priority)
    return candidates[:limit]
