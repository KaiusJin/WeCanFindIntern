"""Recommend v2: hard SearchScope, Ranker v5, competitiveness bands, exploration (§6)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any, Literal

from pydantic import BaseModel, Field

from wecanfindintern.domain.roles import ROLE_FAMILIES
from wecanfindintern.domain.skills import skill_key
from wecanfindintern.feedback.domain.features import extract_job_features
from wecanfindintern.feedback.domain.learner import LearnedFeedbackModel
from wecanfindintern.feedback.models import CareerPreferenceItem
from wecanfindintern.knowledge.models import KnowledgeSkill

RANKER_VERSION = "recommend.v5"
VALID_SOURCES = frozenset({"public", "waterloo_work"})
VALID_WORK_MODES = frozenset({"remote", "hybrid", "onsite"})
VALID_ROLE_FAMILIES = frozenset(ROLE_FAMILIES)


class SearchScope(BaseModel):
    sources: list[Literal["public", "waterloo_work"]] = Field(
        default_factory=lambda: ["public", "waterloo_work"]
    )
    role_families: list[str] = Field(default_factory=list)
    title_keywords: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    work_modes: list[Literal["remote", "hybrid", "onsite"]] = Field(default_factory=list)
    terms: list[str] = Field(default_factory=list)
    excluded_companies: list[str] = Field(default_factory=list)
    posted_within_days: int | None = Field(default=None, ge=1, le=365)


def validate_scope(scope: SearchScope) -> tuple[SearchScope, list[str]]:
    """Drop invalid vocabulary values and report warnings."""

    warnings: list[str] = []
    valid_roles = []
    for r in scope.role_families:
        low = r.strip().lower()
        if low in VALID_ROLE_FAMILIES:
            if low not in valid_roles:
                valid_roles.append(low)
        else:
            warnings.append(f"Dropped unknown role_family: {r}")

    cleaned = scope.model_copy(
        update={
            "sources": list(dict.fromkeys(scope.sources)) or ["public", "waterloo_work"],
            "role_families": valid_roles,
            "title_keywords": [k.strip().lower() for k in scope.title_keywords if k.strip()],
            "locations": [loc.strip().lower() for loc in scope.locations if loc.strip()],
            "work_modes": list(dict.fromkeys(scope.work_modes)),
            "terms": [t.strip().lower() for t in scope.terms if t.strip()],
            "excluded_companies": [
                c.strip().lower() for c in scope.excluded_companies if c.strip()
            ],
        }
    )
    return cleaned, warnings


def merge_scopes(
    *,
    message_scope: SearchScope | None = None,
    session_scope: SearchScope | None = None,
    preferences: list[CareerPreferenceItem] | None = None,
) -> SearchScope:
    """Merge scope with priority: message > session > hard career_preferences (§6.1)."""

    hard: dict[str, Any] = {}
    for pref in preferences or []:
        if pref.hard and pref.value:
            hard[pref.key] = pref.value

    base = SearchScope(
        role_families=list(hard.get("target_roles") or []),
        locations=list(hard.get("locations") or []),
        work_modes=[w for w in (hard.get("work_modes") or []) if w in VALID_WORK_MODES],
        terms=list(hard.get("terms") or []),
        excluded_companies=list(hard.get("excluded_companies") or []),
    )

    for layer in (session_scope, message_scope):
        if layer is None:
            continue
        data = base.model_dump()
        for field_name in (
            "sources",
            "role_families",
            "title_keywords",
            "locations",
            "work_modes",
            "terms",
        ):
            val = getattr(layer, field_name)
            if val:
                data[field_name] = list(val)
        if layer.excluded_companies:
            merged_ex = list(
                dict.fromkeys([*data["excluded_companies"], *layer.excluded_companies])
            )
            data["excluded_companies"] = merged_ex
        if layer.posted_within_days is not None:
            data["posted_within_days"] = layer.posted_within_days
        base = SearchScope.model_validate(data)

    cleaned, _ = validate_scope(base)
    return cleaned


def matches_hard_scope(
    job: Mapping[str, Any],
    scope: SearchScope,
    *,
    banned: set[tuple[str, str]] | None = None,
    now: datetime | None = None,
) -> bool:
    """Strict hard-constraint filter: a job outside scope is NEVER returned."""

    source = str(job.get("source") or "public").strip().lower()
    if scope.sources and source not in scope.sources:
        return False

    feats = extract_job_features(job)
    if feats.company and feats.company in scope.excluded_companies:
        return False

    for b_feat, b_val in banned or set():
        if b_feat == "company" and feats.company == b_val:
            return False
        if b_feat == "role_family" and feats.role_family == b_val:
            return False
        if b_feat == "location" and b_val in feats.location:
            return False
        if b_feat == "work_mode" and feats.work_mode == b_val:
            return False

    if scope.role_families and feats.role_family not in scope.role_families:
        return False

    if scope.title_keywords:
        title_low = str(job.get("title") or "").lower()
        if not any(kw in title_low for kw in scope.title_keywords):
            return False

    if scope.locations:
        loc_haystack = f"{feats.location} {feats.region}".strip()
        if not any(loc in loc_haystack for loc in scope.locations):
            return False

    # Many postings never state a work mode; keep those rather than hide them.
    known_mode = feats.work_mode not in ("", "unknown")
    if scope.work_modes and known_mode and feats.work_mode not in scope.work_modes:
        return False

    if scope.terms and not any(t in feats.term for t in scope.terms):
        return False

    if scope.posted_within_days is not None and job.get("date_posted"):
        ref = now or datetime.now(UTC)
        try:
            posted = datetime.fromisoformat(str(job["date_posted"])[:10]).replace(tzinfo=UTC)
            if ref - posted > timedelta(days=scope.posted_within_days):
                return False
        except ValueError:
            pass

    return True


def _skill_base_score(
    job_skills: list[str],
    skill_graph: list[KnowledgeSkill],
    existing_base: float | None = None,
) -> tuple[float, list[str]]:
    """Compute base score (0..100) using Wiki skill weights (L>=2 -> 1.0, L1 -> 0.5)."""

    if not job_skills or not skill_graph:
        return (float(existing_base) if existing_base is not None else 50.0), []

    by_key = {s.skill_key: s for s in skill_graph}
    matched: list[str] = []
    credit = 0.0
    for sk in job_skills:
        canon = skill_key(sk)
        known = by_key.get(canon)
        if known is not None and known.level >= 1:
            matched.append(known.display)
            credit += 1.0 if known.level >= 2 else 0.5

    ratio = min(1.0, credit / max(len(job_skills), 1))
    wiki_score = 35.0 + 60.0 * ratio
    if existing_base is not None:
        return round(0.5 * float(existing_base) + 0.5 * wiki_score, 2), matched
    return round(wiki_score, 2), matched


def learned_adjustment(
    feats: Any,
    model: LearnedFeedbackModel,
    *,
    explicit_features: set[str] | frozenset[str] = frozenset(),
    boosts: Mapping[tuple[str, str], float] | None = None,
) -> tuple[float, str | None, bool]:
    """Score points (-15..15) from learned affinities, a reason, and role uncertainty.

    Features the user set explicitly are left to their preferences (§5.6).
    """

    values: list[float] = []
    uncertain = False
    best: tuple[float, str] | None = None
    for feat_name, feat_val in (
        ("company", feats.company),
        ("role_family", feats.role_family),
        ("location", feats.location),
        ("region", feats.region),
        ("work_mode", feats.work_mode),
    ):
        if not feat_val:
            continue
        if boosts and (feat_name, feat_val) in boosts:
            values.append(boosts[(feat_name, feat_val)])
        if feat_name in explicit_features:
            continue
        if feat_name == "role_family" and model.counts.get(feat_name, {}).get(feat_val, 0) < 3:
            uncertain = True
        aff = model.affinities.get(feat_name, {}).get(feat_val)
        if aff is not None:
            values.append(aff)
            if aff > 0.25 and (best is None or aff > best[0]):
                best = (aff, f"Matches your interest in {feat_val}")
    points = 15.0 * (sum(values) / len(values)) if values else 0.0
    return points, (best[1] if best else None), uncertain


def is_banned(feats: Any, model: LearnedFeedbackModel) -> bool:
    for feat, value in model.banned:
        if feat == "company" and feats.company == value:
            return True
        if feat == "role_family" and feats.role_family == value:
            return True
        if feat == "work_mode" and feats.work_mode == value:
            return True
        if feat == "location" and value and value in feats.location:
            return True
    return False


def rank_candidates_v5(
    candidates: list[dict[str, Any]],
    *,
    scope: SearchScope,
    skill_graph: list[KnowledgeSkill] | None = None,
    feedback_model: LearnedFeedbackModel | None = None,
    preferences: list[CareerPreferenceItem] | None = None,
    session_boosts: dict[tuple[str, str], float] | None = None,
    seen_keys: set[tuple[str, str]] | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Rank in-scope candidates with Ranker v5 formula, diversity, and 20% exploration."""

    model = feedback_model or LearnedFeedbackModel()
    skills = skill_graph or []
    seen = seen_keys or set()
    boosts = session_boosts or {}

    # Explicit preferences override learned affinities on the same feature (§5.6)
    explicit_features: set[str] = set()
    soft_prefs: dict[str, set[str]] = {}
    pref_to_feature = {
        "target_roles": "role_family",
        "locations": "location",
        "work_modes": "work_mode",
        "terms": "term",
    }
    for pref in preferences or []:
        feat = pref_to_feature.get(pref.key)
        if feat and pref.value:
            explicit_features.add(feat)
            if not pref.hard:
                vals = pref.value if isinstance(pref.value, list) else [pref.value]
                soft_prefs[feat] = {str(v).strip().lower() for v in vals if str(v).strip()}

    scored: list[dict[str, Any]] = []
    for job in candidates:
        src = str(job.get("source") or "public")
        jid = str(job.get("job_id") or job.get("id") or "")
        if not jid or (src, jid) in seen:
            continue
        if not matches_hard_scope(job, scope, banned=model.banned):
            continue

        feats = extract_job_features(job)
        base, matched_skills = _skill_base_score(
            feats.skills, skills, existing_base=job.get("match_score")
        )

        learned, best_reason, uncertain = learned_adjustment(
            feats, model, explicit_features=explicit_features, boosts=boosts
        )
        best_aff_reason = (1.0, best_reason) if best_reason else None

        # Soft explicit preference bonus (+8)
        explicit_bonus = 0.0
        explicit_hit = False
        for feat_name, wanted in soft_prefs.items():
            val = getattr(feats, feat_name, "")
            if val and any(w in val for w in wanted):
                explicit_bonus = 8.0
                explicit_hit = True
                break

        # Competitiveness band (§5.4 & §6.3)
        band = "safe" if base >= 78 else ("match" if base >= 55 else "reach")
        comp = model.competitiveness.get(feats.role_family) or {}
        low_conversion = comp.get("applies", 0) >= 5 and comp.get("interview_rate", 1.0) < 0.15
        if low_conversion:
            band = "match" if band == "safe" else "reach"

        band_adjust = {"reach": -6.0, "match": 0.0, "safe": 2.0}[band]
        final_score = round(max(0.0, min(100.0, base + learned + explicit_bonus + band_adjust)), 2)

        reasons: list[str] = []
        if matched_skills:
            reasons.append(f"Skills match: {', '.join(matched_skills[:3])}")
        if best_aff_reason:
            reasons.append(best_aff_reason[1])
        elif explicit_hit:
            reasons.append("Matches your saved preferences")
        elif scope.locations:
            reasons.append("Within your target location scope")

        scored.append(
            {
                **job,
                "source": src,
                "job_id": jid,
                "match_score": round(final_score),
                "_base": base,
                "_final": final_score,
                "_company": feats.company or jid,
                "_role_family": feats.role_family,
                "_uncertain": uncertain,
                "matched_skills": matched_skills,
                "band": band,
                "exploration": False,
                "reasons": reasons[:2],
            }
        )

    if not scored:
        return []

    scored.sort(key=lambda x: -x["_final"])
    base_median = median(item["_base"] for item in scored)
    explore_quota = max(1, round(limit * 0.2)) if limit >= 5 else 0
    reach_cap = max(
        1,
        round(
            limit
            * (
                0.15
                if any(
                    c.get("applies", 0) >= 5 and c.get("interview_rate", 1.0) < 0.15
                    for c in model.competitiveness.values()
                )
                else 0.30
            )
        ),
    )

    selected: list[dict[str, Any]] = []
    company_counts: Counter[str] = Counter()
    reach_count = 0

    def _can_pick(item: dict[str, Any]) -> bool:
        if company_counts[item["_company"]] >= 2:
            return False
        return not (item["band"] == "reach" and reach_count >= reach_cap)

    # First pick exploration candidates (in-scope, uncertain, base >= median)
    explore_picks: list[dict[str, Any]] = []
    for item in scored:
        if len(explore_picks) >= explore_quota:
            break
        if item["_uncertain"] and item["_base"] >= base_median and _can_pick(item):
            copy = {
                **item,
                "exploration": True,
                "reasons": [
                    f"Explore: less-seen {item['_role_family']} roles",
                    *item["reasons"],
                ][:2],
            }
            explore_picks.append(copy)
            company_counts[item["_company"]] += 1
            if item["band"] == "reach":
                reach_count += 1

    picked_ids = {(p["source"], p["job_id"]) for p in explore_picks}

    # Fill remaining slots by final score
    for item in scored:
        if len(selected) + len(explore_picks) >= limit:
            break
        if (item["source"], item["job_id"]) in picked_ids:
            continue
        if not _can_pick(item):
            continue
        selected.append(item)
        picked_ids.add((item["source"], item["job_id"]))
        company_counts[item["_company"]] += 1
        if item["band"] == "reach":
            reach_count += 1

    # Cold-start fallback: if reach_cap left unfilled slots, fill with in-scope candidates
    if len(selected) + len(explore_picks) < limit:
        for item in scored:
            if len(selected) + len(explore_picks) >= limit:
                break
            if (item["source"], item["job_id"]) in picked_ids:
                continue
            if company_counts[item["_company"]] >= 2:
                continue
            selected.append(item)
            picked_ids.add((item["source"], item["job_id"]))
            company_counts[item["_company"]] += 1

    final_list = selected + explore_picks
    for row in final_list:
        for internal in ("_base", "_final", "_company", "_role_family", "_uncertain"):
            row.pop(internal, None)
    return final_list
