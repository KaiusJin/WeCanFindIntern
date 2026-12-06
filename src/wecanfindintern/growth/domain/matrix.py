"""Pure requirement matrix aggregation and deterministic fallback extraction (§4.2)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from wecanfindintern.domain.skills import skill_key
from wecanfindintern.growth.models import MatrixRow, RequirementItem


def fallback_requirements_from_job(job: Mapping[str, Any]) -> list[RequirementItem]:
    """Deterministic fallback when LLM requirement extraction fails or is skipped."""

    items: list[RequirementItem] = []
    seen: set[str] = set()
    for field_name, must in (("skill_tags", True), ("requirement_tags", True)):
        raw = job.get(field_name) or []
        if isinstance(raw, str):
            raw = [part.strip() for part in raw.split(",") if part.strip()]
        for token in raw:
            display = str(token).strip()
            key = skill_key(display)
            if key and key not in seen:
                seen.add(key)
                items.append(
                    RequirementItem(
                        skill_key=key,
                        display=display,
                        kind="hard_skill",
                        must=must,
                        evidence=f"Listed in {field_name}",
                    )
                )
    return items


def build_requirement_matrix(per_job_reqs: list[list[RequirementItem]]) -> list[MatrixRow]:
    """Aggregate normalized requirements across N jobs: weight = (freq/N) * (1.5 if must>=0.5)."""

    sample_size = max(len(per_job_reqs), 1)
    grouped: dict[str, dict[str, Any]] = {}

    for job_reqs in per_job_reqs:
        seen_in_job: set[str] = set()
        for req in job_reqs:
            key = skill_key(req.skill_key) or skill_key(req.display)
            if not key or key in seen_in_job:
                continue
            seen_in_job.add(key)
            entry = grouped.get(key)
            if entry is None:
                grouped[key] = {
                    "skill_key": key,
                    "display": req.display.strip() or key,
                    "kind": req.kind,
                    "freq": 1,
                    "must_count": 1 if req.must else 0,
                    "level_hint": req.level_hint,
                    "evidence": [req.evidence] if req.evidence else [],
                }
            else:
                entry["freq"] += 1
                if req.must:
                    entry["must_count"] += 1
                if req.level_hint is not None:
                    prev = entry["level_hint"]
                    entry["level_hint"] = max(prev, req.level_hint) if prev else req.level_hint
                if req.evidence and len(entry["evidence"]) < 3:
                    entry["evidence"].append(req.evidence)

    rows: list[MatrixRow] = []
    for entry in grouped.values():
        freq = int(entry["freq"])
        must_ratio = entry["must_count"] / max(freq, 1)
        weight = (freq / sample_size) * (1.5 if must_ratio >= 0.5 else 1.0)
        rows.append(
            MatrixRow(
                skill_key=entry["skill_key"],
                display=entry["display"],
                kind=entry["kind"],
                frequency=freq,
                sample_size=sample_size,
                must_ratio=round(must_ratio, 3),
                weight=round(weight, 4),
                level_hint=entry["level_hint"],
                evidence=entry["evidence"],
            )
        )

    rows.sort(key=lambda r: (-r.weight, -r.frequency, r.skill_key))
    return rows
