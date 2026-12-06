#!/usr/bin/env python3
"""Offline chronological replay evaluation for Feedback Ranker v5 (§5.8).

Computes HR@5, HR@10, and NDCG@10 vs. a no-learning baseline over recorded
`interaction_events` grouped by `request_id`.
"""

from __future__ import annotations

import asyncio
import math
import sys
from collections import defaultdict

from wecanfindintern.db.pool import Database
from wecanfindintern.feedback.domain.learner import compute_affinities_and_competitiveness
from wecanfindintern.feedback.models import InteractionEventRecord
from wecanfindintern.feedback.repository import FeedbackRepository
from wecanfindintern.platform.config import Settings
from wecanfindintern.recommendations.scoped import SearchScope, rank_candidates_v5

MIN_POSITIVE_EVENTS = 20


def _dcg_at_k(ranked_ids: list[str], target_id: str, k: int) -> float:
    for idx, jid in enumerate(ranked_ids[:k], start=1):
        if jid == target_id:
            return 1.0 / math.log2(idx + 1)
    return 0.0


def evaluate_events(events: list[InteractionEventRecord]) -> dict[str, float] | None:
    ordered = sorted(events, key=lambda e: e.occurred_at)
    positives = [e for e in ordered if e.event_type in {"save", "apply"} and e.request_id]
    if len(positives) < MIN_POSITIVE_EVENTS:
        return None

    impressions_by_req: dict[str, list[InteractionEventRecord]] = defaultdict(list)
    for ev in ordered:
        if ev.event_type == "impression" and ev.request_id:
            impressions_by_req[ev.request_id].append(ev)

    metrics = {
        "baseline_hr5": 0.0,
        "baseline_hr10": 0.0,
        "baseline_ndcg10": 0.0,
        "learned_hr5": 0.0,
        "learned_hr10": 0.0,
        "learned_ndcg10": 0.0,
    }
    evaluated = 0
    scope = SearchScope()

    for pos in positives:
        cands_ev = impressions_by_req.get(pos.request_id or "", [])
        if len(cands_ev) < 2:
            continue
        prior = [e for e in ordered if e.occurred_at < pos.occurred_at]
        model = compute_affinities_and_competitiveness(prior, now=pos.occurred_at)
        cand_dicts = [
            {
                "source": c.job_source,
                "job_id": c.job_id,
                "company_name": c.features.get("company", ""),
                "title": c.features.get("role_family", ""),
                "location_text": c.features.get("location", ""),
                "region_code": c.features.get("region", ""),
                "work_mode": c.features.get("work_mode", ""),
                "skill_tags": c.features.get("skills", []),
            }
            for c in cands_ev
        ]
        base_ranked = [r["job_id"] for r in rank_candidates_v5(cand_dicts, scope=scope, limit=10)]
        learned_ranked = [
            r["job_id"]
            for r in rank_candidates_v5(cand_dicts, scope=scope, feedback_model=model, limit=10)
        ]

        metrics["baseline_hr5"] += 1.0 if pos.job_id in base_ranked[:5] else 0.0
        metrics["baseline_hr10"] += 1.0 if pos.job_id in base_ranked[:10] else 0.0
        metrics["baseline_ndcg10"] += _dcg_at_k(base_ranked, pos.job_id, 10)

        metrics["learned_hr5"] += 1.0 if pos.job_id in learned_ranked[:5] else 0.0
        metrics["learned_hr10"] += 1.0 if pos.job_id in learned_ranked[:10] else 0.0
        metrics["learned_ndcg10"] += _dcg_at_k(learned_ranked, pos.job_id, 10)
        evaluated += 1

    if evaluated == 0:
        return None
    return {k: round(v / evaluated, 4) for k, v in metrics.items()}


async def _main() -> int:
    db = Database(Settings.from_env())
    await db.open()
    try:
        repo = FeedbackRepository(db.user)
        events = await repo.list_events(limit=10_000)
        result = evaluate_events(events)
        if result is None:
            print(
                f"Not enough positive request-linked events (need >= {MIN_POSITIVE_EVENTS} "
                "save/apply events with request_id) to run offline evaluation."
            )
            return 0
        print("Offline Feedback Ranker Evaluation:")
        for key, value in result.items():
            print(f"  {key}: {value:.4f}")
        return 0
    finally:
        await db.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
