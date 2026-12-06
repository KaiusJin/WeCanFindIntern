"""Pure feedback learning: preference affinities, competitiveness, and Rocchio (§5.3–5.5)."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

import numpy as np

from wecanfindintern.feedback.models import FeedbackOverride, InteractionEventRecord

BASE_WEIGHTS: dict[str, float] = {
    "open": 0.3,
    "save": 1.0,
    "apply": 2.0,
    "more_like": 1.5,
    "unsave": -0.5,
    "dismiss": -2.0,
    "less_like": -1.5,
}

REASON_FEATURE_MAP: dict[str, tuple[str, ...]] = {
    "company": ("company",),
    "location": ("location", "region"),
    "role": ("role_family",),
    "seniority": ("seniority",),
    "work_mode": ("work_mode",),
}

SCALAR_FEATURES: tuple[str, ...] = (
    "company",
    "role_family",
    "seniority",
    "location",
    "region",
    "work_mode",
    "opportunity_type",
    "term",
)


@dataclass(slots=True)
class LearnedFeedbackModel:
    affinities: dict[str, dict[str, float]] = field(default_factory=dict)
    counts: dict[str, dict[str, int]] = field(default_factory=dict)
    competitiveness: dict[str, dict[str, float]] = field(default_factory=dict)
    banned: set[tuple[str, str]] = field(default_factory=set)
    event_count: int = 0


def _decay(occurred_at: datetime, now: datetime) -> float:
    ts = occurred_at if occurred_at.tzinfo else occurred_at.replace(tzinfo=UTC)
    age_days = max(0.0, (now - ts).total_seconds() / 86400.0)
    return 0.5 ** (age_days / 30.0)


def _event_signal(
    event: InteractionEventRecord,
    *,
    now: datetime,
    opened_jobs: set[tuple[str, str]],
) -> float:
    etype = event.event_type
    if etype == "dwell":
        weight = 0.6 if (event.dwell_ms or 0) >= 20_000 else 0.0
    elif etype == "impression":
        if (event.job_source, event.job_id) in opened_jobs:
            return 0.0
        pos = 1.0 / math.log2(max(event.rank or 1, 1) + 1.0)
        weight = -0.05 * pos
    else:
        weight = BASE_WEIGHTS.get(etype, 0.0)
    if weight == 0.0:
        return 0.0
    return weight * _decay(event.occurred_at, now)


def compute_affinities_and_competitiveness(
    events: list[InteractionEventRecord],
    *,
    overrides: list[FeedbackOverride] | None = None,
    now: datetime | None = None,
    competitiveness_min_age_days: int = 21,
) -> LearnedFeedbackModel:
    """Compute shrunk preference affinities and Beta-smoothed competitiveness rates."""

    ref = now or datetime.now(UTC)
    opened_jobs = {
        (e.job_source, e.job_id)
        for e in events
        if e.event_type in {"open", "dwell", "save", "apply"}
    }

    sums: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    # Track per-job outcomes for competitiveness
    applies_by_job: dict[tuple[str, str], InteractionEventRecord] = {}
    interviewed_jobs: set[tuple[str, str]] = set()
    offered_jobs: set[tuple[str, str]] = set()

    for event in events:
        key = (event.job_source, event.job_id)
        if event.event_type == "apply":
            applies_by_job[key] = event
        elif event.event_type == "interview":
            interviewed_jobs.add(key)
        elif event.event_type == "offer":
            offered_jobs.add(key)

        sig = _event_signal(event, now=ref, opened_jobs=opened_jobs)
        if sig == 0.0:
            continue

        feats = event.features or {}
        target_features: tuple[str, ...] | None = None
        mult = 1.0
        if event.event_type in {"dismiss", "less_like"}:
            if event.reason and event.reason in REASON_FEATURE_MAP:
                target_features = REASON_FEATURE_MAP[event.reason]
            else:
                mult = 0.5

        for feat in SCALAR_FEATURES:
            if target_features is not None and feat not in target_features:
                continue
            val = str(feats.get(feat) or "").strip().lower()
            if not val:
                continue
            sums[feat][val] += sig * mult
            counts[feat][val] += 1

        if target_features is None:
            skills = [str(s).strip().lower() for s in (feats.get("skills") or []) if str(s).strip()]
            if skills:
                share = (sig * mult) / len(skills)
                for skill in skills:
                    sums["skills"][skill] += share
                    counts["skills"][skill] += 1

    affinities: dict[str, dict[str, float]] = {}
    for feat, by_val in sums.items():
        affinities[feat] = {}
        for val, total_s in by_val.items():
            n = counts[feat][val]
            affinities[feat][val] = round(math.tanh(total_s / 3.0) * (n / (n + 3.0)), 4)

    # Apply overrides (pin, ban, reset)
    banned: set[tuple[str, str]] = set()
    for ov in overrides or []:
        f = ov.feature.strip().lower()
        v = ov.value.strip().lower()
        if ov.action == "pin":
            affinities.setdefault(f, {})[v] = 1.0
        elif ov.action == "reset":
            if f in affinities:
                affinities[f].pop(v, None)
            if f in counts:
                counts[f].pop(v, None)
        elif ov.action == "ban":
            banned.add((f, v))
            affinities.setdefault(f, {})[v] = -1.0

    # Competitiveness by role_family and role_family:seniority (§5.4)
    bucket_applies: dict[str, int] = defaultdict(int)
    bucket_interviews: dict[str, int] = defaultdict(int)
    bucket_offers: dict[str, int] = defaultdict(int)

    for job_key, apply_event in applies_by_job.items():
        ts = (
            apply_event.occurred_at
            if apply_event.occurred_at.tzinfo
            else apply_event.occurred_at.replace(tzinfo=UTC)
        )
        age_days = (ref - ts).total_seconds() / 86400.0
        if age_days < competitiveness_min_age_days:
            continue
        rf = str((apply_event.features or {}).get("role_family") or "other").strip().lower()
        sen = str((apply_event.features or {}).get("seniority") or "intern").strip().lower()
        for bucket in (rf, f"{rf}:{sen}"):
            bucket_applies[bucket] += 1
            if job_key in interviewed_jobs:
                bucket_interviews[bucket] += 1
            if job_key in offered_jobs:
                bucket_offers[bucket] += 1

    competitiveness: dict[str, dict[str, float]] = {}
    for bucket, applies in bucket_applies.items():
        interviews = bucket_interviews[bucket]
        offers = bucket_offers[bucket]
        competitiveness[bucket] = {
            "applies": float(applies),
            "interviews": float(interviews),
            "offers": float(offers),
            "interview_rate": round((interviews + 1.0) / (applies + 4.0), 4),
            "offer_rate": round((offers + 0.5) / (interviews + 2.0), 4),
        }

    return LearnedFeedbackModel(
        affinities=affinities,
        counts={k: dict(v) for k, v in counts.items()},
        competitiveness=competitiveness,
        banned=banned,
        event_count=len(events),
    )


def rocchio_adjust(
    query_vec: list[float],
    *,
    pos_vectors: list[tuple[list[float], float]],
    neg_vectors: list[tuple[list[float], float]] | None = None,
    alpha: float = 1.0,
    beta: float = 0.3,
    gamma: float = 0.15,
    min_pos: int = 3,
) -> list[float]:
    """Rocchio query expansion: normalize(alpha*q + beta*pos - gamma*neg) when pos >= min_pos."""

    q = np.asarray(query_vec, dtype=np.float32)
    if len(pos_vectors) < min_pos or q.size == 0:
        return list(query_vec)

    def _weighted_avg(pairs: list[tuple[list[float], float]]) -> np.ndarray | None:
        valid = [
            (np.asarray(v, dtype=np.float32), float(w))
            for v, w in pairs
            if len(v) == q.size and w > 0
        ]
        if not valid:
            return None
        total_w = sum(w for _, w in valid)
        if total_w <= 0:
            return None
        acc = np.zeros_like(q)
        for vec, w in valid:
            acc += vec * (w / total_w)
        return acc

    pos_avg = _weighted_avg(pos_vectors)
    neg_avg = _weighted_avg(neg_vectors or [])
    adjusted = alpha * q
    if pos_avg is not None:
        adjusted = adjusted + beta * pos_avg
    if neg_avg is not None:
        adjusted = adjusted - gamma * neg_avg
    norm = float(np.linalg.norm(adjusted))
    if norm <= 1e-8:
        return list(query_vec)
    return (adjusted / norm).tolist()
