"""HTTP route and serializer for exporting tracked applications to CSV."""

from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from wecanfindintern.tracker.features.dependencies import TrackerRepoDep
from wecanfindintern.tracker.models import ApplicationStage, TrackedApplication

router = APIRouter()


@router.get("/export.csv")
async def export_tracker_csv(
    repo: TrackerRepoDep,
    query: str | None = Query(default=None, max_length=200),
    stage: ApplicationStage | None = None,
) -> StreamingResponse:
    items = await repo.list_all_for_export(query=query, stage=stage)
    return StreamingResponse(
        iter([build_tracker_csv(items)]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=applications.csv"},
    )


def build_tracker_csv(items: list[TrackedApplication]) -> str:
    """Serialize tracked applications into the exported CSV text."""

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Company",
            "Role",
            "Stage",
            "Location",
            "Work mode",
            "Source",
            "Applied at",
            "Application deadline",
            "External status",
            "Salary",
            "Job URL",
        ]
    )
    for item in items:
        writer.writerow(
            [
                item.company_name,
                item.title,
                item.stage.value,
                item.location_text or "",
                item.work_mode or "",
                item.source.value,
                item.applied_at.isoformat() if item.applied_at else "",
                item.application_deadline.isoformat()
                if item.application_deadline
                else "",
                item.external_status or "",
                item.salary_text or "",
                item.job_url or "",
            ]
        )
    return output.getvalue()
