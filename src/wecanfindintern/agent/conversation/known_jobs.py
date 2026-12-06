"""Jobs the user can refer to in this turn: attached ones and recently shown ones."""

from __future__ import annotations

from typing import Any

from wecanfindintern.agent.models import AgentMessage


def job_key(job: dict[str, Any]) -> str:
    return f"{job.get('source') or 'public'}:{job.get('job_id')}"


def jobs_from_cards(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    for card in cards:
        data = card.get("data") or {}
        if card.get("kind") == "jobs":
            jobs.extend(item for item in data.get("items", []) if item.get("job_id"))
        elif card.get("kind") in {"job_detail", "job_analysis"}:
            job = data.get("job") or {}
            if job.get("job_id"):
                jobs.append(job)
        elif card.get("kind") == "comparison":
            jobs.extend(item for item in data.get("jobs", []) if item.get("job_id"))
    return jobs


def collect_known_jobs(
    attached: list[dict[str, Any]], history: list[AgentMessage], *, limit: int = 30
) -> list[dict[str, Any]]:
    """Attached jobs first, then jobs from the newest assistant cards."""

    known: dict[str, dict[str, Any]] = {}
    for job in attached:
        entry = {
            "job_id": job.get("id"),
            "source": job.get("source", "public"),
            "title": job.get("title"),
            "company": job.get("company"),
            "attached": True,
        }
        known.setdefault(job_key(entry), entry)
    for message in reversed(history):
        if message.role != "assistant":
            continue
        for job in jobs_from_cards(message.cards):
            known.setdefault(job_key(job), job)
        if len(known) >= limit:
            break
    return list(known.values())[:limit]


def render_known_jobs(jobs: list[dict[str, Any]]) -> str:
    if not jobs:
        return "(none)"
    lines = []
    for index, job in enumerate(jobs, start=1):
        marker = " (attached)" if job.get("attached") else ""
        lines.append(
            f"{index}. source={job.get('source') or 'public'} job_id={job.get('job_id')} | "
            f"{job.get('title') or 'untitled'} @ {job.get('company') or 'unknown'}{marker}"
        )
    return "\n".join(lines)
