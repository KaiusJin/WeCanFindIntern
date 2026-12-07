"""ScopedRecommend LangGraph workflow: hard scope -> rank v5 -> multi-turn feedback (§6.4)."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from wecanfindintern.agent.job_access import dedupe_jobs
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.events import emit_card, emit_step, emit_text, say
from wecanfindintern.agent.runtime.interrupts import ask
from wecanfindintern.agent.workflows.recall import scoped_recall
from wecanfindintern.domain.roles import role_search_query
from wecanfindintern.feedback.domain.features import extract_job_features
from wecanfindintern.feedback.domain.learner import LearnedFeedbackModel
from wecanfindintern.feedback.models import InteractionEventIn
from wecanfindintern.feedback.public import FeedbackFacade
from wecanfindintern.knowledge.domain.profile_skills import merge_profile_skills
from wecanfindintern.knowledge.public import KnowledgeFacade
from wecanfindintern.recommendations.scoped import (
    RANKER_VERSION,
    SearchScope,
    merge_scopes,
    rank_candidates_v5,
)

MAX_RECOMMEND_ROUNDS = 5


class ScopedRecommendState(TypedDict, total=False):
    language: str
    message_scope: dict[str, Any]
    inferred_scope: bool
    scope: dict[str, Any]
    limit: int
    round: int
    seen_keys: list[list[str]]
    session_boosts: dict[str, float]  # "feature|value" -> boost
    last_items: list[dict[str, Any]]
    last_request_id: str
    feedback: dict[str, Any]
    done: bool
    result: dict[str, Any]


def _decode_boosts(raw: dict[str, float] | None) -> dict[tuple[str, str], float]:
    out: dict[tuple[str, str], float] = {}
    for k, v in (raw or {}).items():
        if "|" in k:
            f, val = k.split("|", 1)
            out[(f, val)] = float(v)
    return out


async def build_scope(
    state: ScopedRecommendState, runtime: Runtime[RunContext]
) -> ScopedRecommendState:
    feedback: FeedbackFacade | None = runtime.context.deps.services.get("feedback")
    prefs = await feedback.get_preferences() if feedback is not None else []
    msg_scope = (
        SearchScope.model_validate(state["message_scope"]) if state.get("message_scope") else None
    )
    merged = merge_scopes(message_scope=msg_scope, preferences=prefs)
    return {
        "scope": merged.model_dump(mode="json"),
        "round": 0,
        "limit": int(state.get("limit") or 8),
        "seen_keys": [],
        "session_boosts": {},
        "done": False,
    }


def _after_build_scope(state: ScopedRecommendState) -> str:
    return "confirm_scope" if state.get("inferred_scope") else "recall_and_rank"


def confirm_scope(state: ScopedRecommendState) -> ScopedRecommendState:
    """Interrupt node: let the user verify or edit inferred scope constraints."""

    decision = ask(
        "scope",
        {
            "scope": state.get("scope") or {},
            "editable_fields": [
                "role_families",
                "locations",
                "work_modes",
                "excluded_companies",
                "posted_within_days",
            ],
        },
    )
    updated = decision.get("scope") if isinstance(decision, dict) else None
    if isinstance(updated, dict):
        return {"scope": SearchScope.model_validate(updated).model_dump(mode="json")}
    return {}


async def recall_and_rank(
    state: ScopedRecommendState, runtime: Runtime[RunContext]
) -> ScopedRecommendState:
    language = state.get("language", "en")
    rnd = int(state.get("round") or 0) + 1
    emit_step(
        "recall_and_rank", say(language, "范围内召回与排序", "Ranking in-scope jobs"), "started"
    )

    scope = SearchScope.model_validate(state.get("scope") or {})
    deps = runtime.context.deps
    knowledge: KnowledgeFacade | None = deps.services.get("knowledge")
    feedback: FeedbackFacade | None = deps.services.get("feedback")

    profile = await deps.profile_repo.get_profile()
    skill_graph = (
        await knowledge.effective_skills(profile)
        if knowledge is not None
        else merge_profile_skills([], profile)
    )
    prefs = await feedback.get_preferences() if feedback is not None else []
    model: LearnedFeedbackModel = (
        await feedback.recompute_model() if feedback is not None else LearnedFeedbackModel()
    )

    # Recall: role families become an OR query of their title words; keywords are added.
    # With embeddings, Wiki + Rocchio vector recall is merged in (§6.2).
    query_parts = [role_search_query(scope.role_families)] if scope.role_families else []
    query_parts += [f'"{keyword}"' for keyword in scope.title_keywords]
    query = " OR ".join(part for part in query_parts if part) or None
    candidates = await scoped_recall(deps, query=query, scope=scope, banned=model.banned, limit=100)

    candidates = dedupe_jobs(candidates)
    seen = {(pair[0], pair[1]) for pair in (state.get("seen_keys") or []) if len(pair) == 2}
    ranked = rank_candidates_v5(
        candidates,
        scope=scope,
        skill_graph=skill_graph,
        feedback_model=model,
        preferences=prefs,
        session_boosts=_decode_boosts(state.get("session_boosts")),
        seen_keys=seen,
        limit=int(state.get("limit") or 8),
    )

    request_id = ""
    if feedback is not None:
        request_id = await feedback.repo.record_recommendation_request(
            surface="assistant",
            scope=scope.model_dump(mode="json"),
            ranker_version=RANKER_VERSION,
        )

    new_seen = list(state.get("seen_keys") or []) + [[r["source"], r["job_id"]] for r in ranked]
    emit_card(
        "jobs",
        {
            "items": ranked,
            "mode": "scoped_recommend",
            "request_id": request_id,
            "round": rnd,
            "scope": scope.model_dump(mode="json"),
        },
    )
    if not ranked and rnd == 1:
        emit_text(
            say(
                language,
                "在这个范围内没有找到岗位。可以放宽地点、工作方式或岗位方向再试。",
                "No jobs match this scope. Try widening the location, work mode or role.",
            )
        )
    elif not ranked:
        emit_text(
            say(
                language,
                "这个范围内的岗位都已经展示过了。",
                "You have seen every job in this scope.",
            )
        )
    emit_step(
        "recall_and_rank", say(language, "范围内召回与排序", "Ranking in-scope jobs"), "finished"
    )
    return {
        "round": rnd,
        "seen_keys": new_seen,
        "last_items": ranked,
        "last_request_id": request_id,
        "done": len(ranked) == 0 or rnd >= MAX_RECOMMEND_ROUNDS,
        "result": {"round": rnd, "count": len(ranked), "request_id": request_id},
    }


def _after_rank(state: ScopedRecommendState) -> str:
    return END if state.get("done") else "await_feedback"


def await_feedback(state: ScopedRecommendState) -> ScopedRecommendState:
    """Interrupt node: collect more_like / less_like / done feedback from user."""

    items = [
        {
            "source": r["source"],
            "job_id": r["job_id"],
            "title": r.get("title", ""),
            "company": r.get("company") or r.get("company_name") or "",
        }
        for r in (state.get("last_items") or [])
    ]
    decision = ask(
        "feedback",
        {"items": items, "actions": ["more_like", "less_like", "done"]},
    )
    return {"feedback": decision}


async def apply_feedback(
    state: ScopedRecommendState, runtime: Runtime[RunContext]
) -> ScopedRecommendState:
    fb = state.get("feedback") or {}
    if fb.get("done") or (not fb.get("more_like") and not fb.get("less_like")):
        return {"done": True}

    items_by_id = {str(r["job_id"]): r for r in (state.get("last_items") or []) if r.get("job_id")}
    scope = SearchScope.model_validate(state.get("scope") or {})
    boosts = dict(state.get("session_boosts") or {})
    events_to_record: list[InteractionEventIn] = []

    for jid in fb.get("more_like") or []:
        job = items_by_id.get(str(jid))
        if not job:
            continue
        feats = extract_job_features(job)
        if feats.role_family:
            boosts[f"role_family|{feats.role_family}"] = 0.5
        if feats.company:
            boosts[f"company|{feats.company}"] = 0.5
        events_to_record.append(
            InteractionEventIn(
                event_type="more_like",
                job_source=job.get("source", "public"),
                job_id=str(jid),
                surface="assistant",
                request_id=state.get("last_request_id") or None,
                features=feats.model_dump(),
            )
        )

    for entry in fb.get("less_like") or []:
        jid = str(entry.get("id") or entry) if isinstance(entry, dict) else str(entry)
        reason = entry.get("reason") if isinstance(entry, dict) else None
        job = items_by_id.get(jid)
        if not job:
            continue
        feats = extract_job_features(job)
        if reason == "company" and feats.company:
            if feats.company not in scope.excluded_companies:
                scope.excluded_companies.append(feats.company)
        elif reason == "role" and feats.role_family:
            boosts[f"role_family|{feats.role_family}"] = -0.7
        elif reason == "work_mode" and feats.work_mode:
            boosts[f"work_mode|{feats.work_mode}"] = -0.7
        else:
            if feats.company:
                boosts[f"company|{feats.company}"] = -0.7
        events_to_record.append(
            InteractionEventIn(
                event_type="less_like",
                job_source=job.get("source", "public"),
                job_id=jid,
                surface="assistant",
                request_id=state.get("last_request_id") or None,
                reason=reason,
                features=feats.model_dump(),
            )
        )

    feedback: FeedbackFacade | None = runtime.context.deps.services.get("feedback")
    if feedback is not None and events_to_record:
        await feedback.record_batch(events_to_record)

    return {
        "scope": scope.model_dump(mode="json"),
        "session_boosts": boosts,
        "done": False,
    }


def _after_feedback(state: ScopedRecommendState) -> str:
    return END if state.get("done") else "recall_and_rank"


def build() -> StateGraph:
    graph = StateGraph(ScopedRecommendState, context_schema=RunContext)
    graph.add_node("build_scope", build_scope)
    graph.add_node("confirm_scope", confirm_scope)
    graph.add_node("recall_and_rank", recall_and_rank)
    graph.add_node("await_feedback", await_feedback)
    graph.add_node("apply_feedback", apply_feedback)

    graph.add_edge(START, "build_scope")
    graph.add_conditional_edges(
        "build_scope", _after_build_scope, ["confirm_scope", "recall_and_rank"]
    )
    graph.add_edge("confirm_scope", "recall_and_rank")
    graph.add_conditional_edges("recall_and_rank", _after_rank, ["await_feedback", END])
    graph.add_edge("await_feedback", "apply_feedback")
    graph.add_conditional_edges("apply_feedback", _after_feedback, ["recall_and_rank", END])
    return graph
