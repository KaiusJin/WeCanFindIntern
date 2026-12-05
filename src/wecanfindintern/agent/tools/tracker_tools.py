"""Application Tracker read and write tools for the AI Agent."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from wecanfindintern.agent.contracts import AgentDeps, ToolError
from wecanfindintern.agent.job_access import (
    resolve_job as _resolve_job,
)
from wecanfindintern.agent.job_access import (
    tracked_application_by_ref as _tracked_application_by_ref,
)
from wecanfindintern.agent.job_access import (
    tracked_external_map as _tracked_external_map,
)
from wecanfindintern.agent.job_access import (
    tracked_public_map as _tracked_public_map,
)
from wecanfindintern.agent.models import (
    AddIntoTrackerArgs,
    JobReference,
    ListTrackerArgs,
    RemoveTrackerArgs,
    UpdateTrackerStageArgs,
)
from wecanfindintern.tracker.models import TrackedApplication
from wecanfindintern.waterlooworks.integrations.tracker import waterlooworks_tracker_fields


async def tool_list_tracker(args: dict[str, Any], deps: AgentDeps, phase: str) -> dict[str, Any]:
    parsed = ListTrackerArgs.model_validate(args)
    items, total = await deps.tracker_repo.list_applications(
        query=parsed.query,
        stage=parsed.stage,
        page_size=min(parsed.limit, 100),
    )
    stats = await deps.tracker_repo.get_stats()
    rows = [
        {
            "application_id": str(item.id),
            "company": item.company_name,
            "title": item.title,
            "stage": item.stage.value,
            "source": item.source.value,
            "job_id": str(item.job_id) if item.job_id else None,
            "external_job_id": item.external_job_id,
            "updated_at": item.updated_at.isoformat(),
        }
        for item in items
    ]
    return {
        "ok": True,
        "data": {"items": rows, "total": total, "stats": stats.model_dump()},
        "used": ["tracker"],
        "summary": (
            f"Tracker: {total} application(s)"
            + (f" in stage '{parsed.stage.value}'" if parsed.stage else "")
            + "."
        ),
        "for_llm": "\n".join(
            f"- [{row['application_id']}] {row['title']} at {row['company']} | "
            f"stage {row['stage']} | source {row['source']}"
            for row in rows[:15]
        )
        or "No tracker records found.",
    }


# ---------------------------------------------------------------------------
# Tracker mutations: adding and stage changes are immediate; removals require approval.
# ---------------------------------------------------------------------------


async def tool_add_into_tracker(
    args: dict[str, Any], deps: AgentDeps, phase: str
) -> dict[str, Any]:
    parsed = AddIntoTrackerArgs.model_validate(args)
    public_tracked = await _tracked_public_map(deps)
    external_tracked = await _tracked_external_map(deps)

    resolved: list[dict[str, Any]] = []
    for ref in parsed.jobs:
        job = await _resolve_job(ref, deps)
        if job is None:
            resolved.append({"job_id": ref.job_id, "source": ref.source, "error": "job_not_found"})
            continue
        tracked = (
            ref.job_id in public_tracked
            if ref.source == "public"
            else ref.job_id in external_tracked
        )
        resolved.append(
            {
                "job_id": ref.job_id,
                "source": ref.source,
                "title": job["title"],
                "company": job.get("company"),
                "already_tracked": tracked,
            }
        )

    results: list[dict[str, Any]] = []
    for entry in resolved:
        if entry.get("error"):
            results.append(
                {
                    "job_id": entry["job_id"],
                    "source": entry["source"],
                    "status": "failed",
                    "error": entry["error"],
                }
            )
            continue
        if entry["already_tracked"]:
            results.append(
                {
                    "job_id": entry["job_id"],
                    "source": entry["source"],
                    "title": entry["title"],
                    "company": entry.get("company"),
                    "status": "already_interested",
                }
            )
            continue
        ref = JobReference(job_id=entry["job_id"], source=entry["source"])
        job = await _resolve_job(ref, deps)
        if job is None:
            results.append(
                {
                    "job_id": entry["job_id"],
                    "source": entry["source"],
                    "status": "failed",
                    "error": "job_not_found",
                }
            )
            continue
        try:
            if ref.source == "public":
                created = await deps.tracker_repo.bookmark_job(UUID(ref.job_id))
            else:
                created = await deps.tracker_repo.bookmark_waterlooworks_job(
                    **waterlooworks_tracker_fields(job)
                )
            results.append(
                {
                    "job_id": ref.job_id,
                    "source": ref.source,
                    "title": entry["title"],
                    "company": entry.get("company"),
                    "status": "added" if created else "failed",
                    "application_id": str(created.id) if created else None,
                }
            )
        except Exception as error:  # pragma: no cover - defensive
            results.append(
                {
                    "job_id": ref.job_id,
                    "source": ref.source,
                    "status": "failed",
                    "error": str(error),
                }
            )
    added = sum(1 for r in results if r["status"] == "added")
    already = sum(1 for r in results if r["status"] == "already_interested")
    failed = sum(1 for r in results if r["status"] == "failed")
    return {
        "ok": True,
        "data": {"results": results},
        "summary": f"Interested: {added} added, {already} already tracked, {failed} failed.",
    }


async def _resolve_tracker_targets(
    application_ids: list[str],
    job_references: list[JobReference],
    deps: AgentDeps,
) -> list[TrackedApplication]:
    targets: list[TrackedApplication] = []
    seen: set[str] = set()
    for raw_id in application_ids:
        try:
            item = await deps.tracker_repo.get_application(UUID(raw_id))
        except (ValueError, TypeError):
            continue
        if item is not None and str(item.id) not in seen:
            targets.append(item)
            seen.add(str(item.id))
    for ref in job_references:
        item = await _tracked_application_by_ref(ref, deps)
        if item is not None and str(item.id) not in seen:
            targets.append(item)
            seen.add(str(item.id))
    return targets


async def tool_update_tracker_stage(
    args: dict[str, Any], deps: AgentDeps, phase: str
) -> dict[str, Any]:
    parsed = UpdateTrackerStageArgs.model_validate(args)
    if not parsed.application_ids and not parsed.job_references:
        raise ToolError("missing_targets", "No tracker records or job references were provided.")
    targets = await _resolve_tracker_targets(parsed.application_ids, parsed.job_references, deps)
    rows = [
        {
            "application_id": str(item.id),
            "title": item.title,
            "company": item.company_name,
            "current_stage": item.stage.value,
            "new_stage": parsed.stage.value,
        }
        for item in targets
    ]
    if not rows:
        return {
            "ok": True,
            "data": {"results": [], "message": "No matching tracker records found."},
            "used": ["tracker"],
            "summary": "No matching tracker records were found.",
        }
    to_change = [row for row in rows if row["current_stage"] != row["new_stage"]]
    changed_ids = [UUID(row["application_id"]) for row in to_change]
    updated = 0
    if changed_ids:
        updated = await deps.tracker_repo.bulk_update(changed_ids, stage=parsed.stage)
    results = [
        {
            "application_id": row["application_id"],
            "title": row["title"],
            "company": row["company"],
            "status": ("updated" if row["current_stage"] != row["new_stage"] else "unchanged"),
        }
        for row in rows
    ]
    return {
        "ok": True,
        "data": {"results": results, "updated": updated},
        "summary": f"Tracker stage updated for {updated} record(s).",
    }


async def tool_remove_from_tracker(
    args: dict[str, Any], deps: AgentDeps, phase: str
) -> dict[str, Any]:
    # Accept the old {"jobs": [...]} shape for persisted approvals and clients
    # created before this tool was generalized to the whole Tracker.
    normalized_args = dict(args)
    legacy_jobs = normalized_args.pop("jobs", None)
    if legacy_jobs is not None:
        normalized_args.setdefault("job_references", legacy_jobs)
    parsed = RemoveTrackerArgs.model_validate(normalized_args)
    if not parsed.application_ids and not parsed.job_references:
        raise ToolError(
            "missing_targets",
            "Provide application_ids or job_references to remove Tracker records.",
        )

    resolved: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_id in parsed.application_ids:
        try:
            application = await deps.tracker_repo.get_application(UUID(raw_id))
        except (TypeError, ValueError):
            application = None
        if application is None:
            resolved.append(
                {
                    "application_id": raw_id,
                    "status": "not_found",
                    "title": None,
                    "company": None,
                    "stage": None,
                }
            )
            continue
        application_id = str(application.id)
        if application_id in seen:
            continue
        seen.add(application_id)
        application_source = getattr(application.source, "value", application.source)
        resolved.append(
            {
                "application_id": application_id,
                "job_id": (
                    str(application.job_id) if application.job_id else application.external_job_id
                ),
                "source": application_source,
                "title": application.title,
                "company": application.company_name,
                "stage": application.stage.value,
                "status": "ready",
            }
        )

    for ref in parsed.job_references:
        application = await _tracked_application_by_ref(ref, deps)
        if application is None:
            resolved.append(
                {
                    "job_id": ref.job_id,
                    "source": ref.source,
                    "status": "not_found",
                    "title": None,
                    "company": None,
                    "stage": None,
                }
            )
            continue
        application_id = str(application.id)
        if application_id in seen:
            continue
        seen.add(application_id)
        resolved.append(
            {
                "application_id": application_id,
                "job_id": ref.job_id,
                "source": ref.source,
                "title": application.title,
                "company": application.company_name,
                "stage": application.stage.value,
                "status": "ready",
            }
        )

    if phase == "plan":
        ready_count = sum(item["status"] == "ready" for item in resolved)
        if ready_count == 0:
            return {
                "ok": True,
                "data": {"results": resolved},
                "summary": "No matching Tracker records were found.",
            }
        return {
            "ok": True,
            "requires_approval": True,
            "preview": {
                "action": "remove_from_tracker",
                "records": resolved,
            },
            "summary": (f"Removing {ready_count} record(s) from the Tracker after confirmation."),
        }

    results: list[dict[str, Any]] = []
    for entry in resolved:
        if entry["status"] == "not_found":
            results.append(
                {
                    "application_id": entry.get("application_id"),
                    "job_id": entry.get("job_id"),
                    "source": entry.get("source"),
                    "status": "not_found",
                }
            )
            continue
        try:
            deleted = await deps.tracker_repo.delete_application(UUID(entry["application_id"]))
            if deleted:
                results.append(
                    {
                        "application_id": entry["application_id"],
                        "job_id": entry.get("job_id"),
                        "source": entry.get("source"),
                        "title": entry.get("title"),
                        "stage": entry.get("stage"),
                        "status": "removed",
                    }
                )
            else:
                results.append(
                    {
                        "application_id": entry["application_id"],
                        "job_id": entry.get("job_id"),
                        "source": entry.get("source"),
                        "title": entry.get("title"),
                        "status": "not_found",
                    }
                )
        except Exception as error:  # pragma: no cover - defensive
            results.append(
                {
                    "application_id": entry.get("application_id"),
                    "job_id": entry.get("job_id"),
                    "source": entry.get("source"),
                    "status": "failed",
                    "error": str(error),
                }
            )
    removed = sum(1 for r in results if r["status"] == "removed")
    missing = sum(1 for r in results if r["status"] == "not_found")
    return {
        "ok": True,
        "data": {"results": results},
        "summary": f"Tracker removal: {removed} removed, {missing} not found.",
    }


