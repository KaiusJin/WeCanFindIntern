"""WikiBuild LangGraph workflow: incremental or full Knowledge Wiki build (§3.4)."""

from __future__ import annotations

import json
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from wecanfindintern.agent.contracts import ToolError
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.events import (
    emit_card,
    emit_progress,
    emit_step,
    emit_text,
    say,
)
from wecanfindintern.agent.runtime.interrupts import ask
from wecanfindintern.agent.runtime.llm import structured
from wecanfindintern.domain.skills import skill_key
from wecanfindintern.knowledge.domain.coverage import assess_coverage
from wecanfindintern.knowledge.domain.profile_sync import propose_profile_sync
from wecanfindintern.knowledge.domain.reconcile import reconcile_claims
from wecanfindintern.knowledge.models import (
    ClaimConflict,
    DraftedPageOutput,
    ExtractedClaimsBatch,
    KnowledgeClaim,
)
from wecanfindintern.knowledge.prompts import (
    draft_page_system_prompt,
    draft_page_user_prompt,
    extract_claims_system_prompt,
    extract_claims_user_prompt,
    known_claims_for_prompt,
)
from wecanfindintern.knowledge.public import KnowledgeFacade
from wecanfindintern.profile.models import ProfilePayload

MAX_QA_ROUNDS = 3


class WikiBuildState(TypedDict, total=False):
    language: str
    mode: str  # "incremental" | "full"
    user_text: str
    round: int
    sources: list[dict[str, str]]
    new_claims: list[dict[str, Any]]
    superseded: list[list[str]]
    conflicts: list[dict[str, Any]]
    gaps: list[dict[str, Any]]
    answers: dict[str, Any]
    asked: list[str]
    draft_pages: list[dict[str, Any]]
    review_decision: dict[str, Any]
    sync_changes: list[dict[str, Any]]
    sync_decision: dict[str, Any]
    result: dict[str, Any]


def _knowledge(runtime: Runtime[RunContext]) -> KnowledgeFacade:
    svc = runtime.context.deps.services.get("knowledge")
    if svc is None:
        raise ToolError("knowledge_unavailable", "Knowledge Wiki service is not configured.")
    return svc


def _page_groups(claims: list[KnowledgeClaim]) -> list[tuple[str, str, str, list[KnowledgeClaim]]]:
    """Group active claims into target Wiki pages: (slug, kind, title, claims)."""

    groups: dict[str, tuple[str, str, list[KnowledgeClaim]]] = {}
    for claim in claims:
        if claim.status != "active":
            continue
        if claim.kind in {"identity", "education", "achievement", "interest"}:
            slug, kind, title = "overview", "overview", "Overview"
        elif claim.kind == "skill":
            slug, kind, title = "skills", "skills", "Skills"
        elif claim.kind == "goal":
            slug, kind, title = "goals", "goals", "Career Goals"
        elif claim.kind in {"work_style", "constraint"}:
            slug, kind, title = "work_style", "work_style", "Work Style & Constraints"
        elif claim.kind == "experience":
            sub = claim.subject_key.removeprefix("experience:")
            slug, kind, title = f"experience/{sub}", "experience", f"Experience: {sub}"
        elif claim.kind == "project":
            sub = claim.subject_key.removeprefix("project:")
            slug, kind, title = f"project/{sub}", "project", f"Project: {sub}"
        else:
            slug, kind, title = "overview", "overview", "Overview"
        if slug not in groups:
            groups[slug] = (kind, title, [])
        groups[slug][2].append(claim)

    return [(slug, kind, title, items) for slug, (kind, title, items) in sorted(groups.items())]


async def collect_sources(state: WikiBuildState, runtime: Runtime[RunContext]) -> WikiBuildState:
    language = state.get("language", "en")
    emit_step("collect_sources", say(language, "收集个人资料", "Collecting sources"), "started")
    mode = state.get("mode") or "incremental"
    sources: list[dict[str, str]] = []

    user_text = (state.get("user_text") or "").strip()
    if user_text:
        sources.append({"label": "user_statement", "text": user_text})

    if mode == "full":
        profile = await runtime.context.deps.profile_repo.get_profile()
        if profile is not None:
            sources.append(
                {
                    "label": "profile",
                    "text": json.dumps(profile.model_dump(mode="json"), ensure_ascii=False)[:10000],
                }
            )

    emit_step("collect_sources", say(language, "收集个人资料", "Collecting sources"), "finished")
    return {"mode": mode, "round": 0, "sources": sources, "new_claims": [], "superseded": []}


async def extract_claims(state: WikiBuildState, runtime: Runtime[RunContext]) -> WikiBuildState:
    language = state.get("language", "en")
    sources = state.get("sources") or []
    if not sources:
        return {}
    emit_step("extract_claims", say(language, "抽取关键事实", "Extracting facts"), "started")
    facade = _knowledge(runtime)
    existing = await facade.list_claims(status="active")

    # Also include claims extracted earlier in this same run
    run_claims = [KnowledgeClaim.model_validate(c) for c in state.get("new_claims") or []]
    combined_existing = [*existing, *run_claims]
    superseded = [list(pair) for pair in state.get("superseded") or []]
    conflicts: list[dict[str, Any]] = list(state.get("conflicts") or [])

    for idx, src in enumerate(sources, start=1):
        emit_progress(
            say(language, "正在抽取事实", "Extracting facts"),
            current=idx,
            total=len(sources),
        )
        batch = await structured(
            runtime.context.deps,
            ExtractedClaimsBatch,
            system=extract_claims_system_prompt(),
            user=extract_claims_user_prompt(
                src["label"], src["text"], known_claims_for_prompt(combined_existing)
            ),
            tier="fast",
        )
        source_type = "profile" if src["label"] == "profile" else "user_statement"
        reconciled = reconcile_claims(
            combined_existing,
            batch.claims,
            source_type=source_type,  # type: ignore[arg-type]
            source_ref=str(runtime.context.session_id),
        )
        run_claims.extend(reconciled.new_claims)
        combined_existing.extend(reconciled.new_claims)
        superseded.extend([[a, b] for a, b in reconciled.superseded])
        conflicts.extend([c.model_dump(mode="json") for c in reconciled.conflicts])

    emit_step("extract_claims", say(language, "抽取关键事实", "Extracting facts"), "finished")
    return {
        "sources": [],
        "new_claims": [c.model_dump(mode="json") for c in run_claims],
        "superseded": superseded,
        "conflicts": conflicts,
    }


async def assess_coverage_node(
    state: WikiBuildState, runtime: Runtime[RunContext]
) -> WikiBuildState:
    facade = _knowledge(runtime)
    existing = await facade.list_claims(status="active")
    run_claims = [KnowledgeClaim.model_validate(c) for c in state.get("new_claims") or []]
    conflicts = [ClaimConflict.model_validate(c) for c in state.get("conflicts") or []]
    skipped = await facade.get_skipped_gaps()
    gaps = assess_coverage(
        [*existing, *run_claims],
        conflicts=conflicts,
        skipped_gaps=skipped,
        max_questions=5,
        language=state.get("language", "en"),
    )
    # Never ask the same question twice in one build.
    asked = set(state.get("asked") or [])
    gaps = [g for g in gaps if g.id not in asked]
    # In incremental mode with no conflicts, only ask if there are high-importance gaps
    if state.get("mode") == "incremental" and not conflicts:
        gaps = [g for g in gaps if g.importance >= 9]
    return {"gaps": [g.model_dump(mode="json") for g in gaps]}


def _after_coverage(state: WikiBuildState) -> str:
    gaps = state.get("gaps") or []
    rnd = int(state.get("round") or 0)
    if gaps and rnd < MAX_QA_ROUNDS:
        return "ask_user"
    return "draft_pages"


def ask_user(state: WikiBuildState) -> WikiBuildState:
    """Interrupt node: ONLY asks the user follow-up questions."""

    gaps = state.get("gaps") or []
    questions = [
        {
            "id": g["id"],
            "text": g["question"],
            "why": g.get("why", ""),
            "optional": True,
        }
        for g in gaps
    ]
    answers = ask("questions", {"questions": questions})
    return {"answers": answers}


async def ingest_answers(state: WikiBuildState, runtime: Runtime[RunContext]) -> WikiBuildState:
    facade = _knowledge(runtime)
    payload = state.get("answers") or {}
    raw_answers = payload.get("answers") or {}
    if not isinstance(raw_answers, dict):
        raw_answers = {}
    asked_now = [str(g["id"]) for g in state.get("gaps") or []]
    answered = {str(qid) for qid, ans in raw_answers.items() if str(ans).strip()}
    # An unanswered question counts as skipped, so it is not asked again for a while.
    skipped = {str(s) for s in payload.get("skipped") or []} | (set(asked_now) - answered)
    if skipped:
        await facade.record_skipped_gaps(sorted(skipped))
    free_text = str(payload.get("text") or "").strip()

    questions = {str(g["id"]): g.get("question", "") for g in state.get("gaps") or []}
    lines = [
        f"- Q: {questions.get(str(qid), qid)}\n  A: {str(ans).strip()}"
        for qid, ans in raw_answers.items()
        if str(ans).strip() and str(qid) not in skipped
    ]
    if not lines and free_text and not answered:
        lines = [f"- {free_text}"]
    sources = [{"label": "user_statement", "text": "\n".join(lines)}] if lines else []

    return {
        "round": int(state.get("round") or 0) + 1,
        "sources": sources,
        "conflicts": [],
        "asked": sorted(set(state.get("asked") or []) | set(asked_now)),
    }


def _after_ingest(state: WikiBuildState) -> str:
    return "extract_claims" if (state.get("sources") or []) else "draft_pages"


async def draft_pages(state: WikiBuildState, runtime: Runtime[RunContext]) -> WikiBuildState:
    language = state.get("language", "en")
    emit_step("draft_pages", say(language, "起草 Wiki 页面", "Drafting Wiki pages"), "started")
    facade = _knowledge(runtime)
    existing_claims = await facade.list_claims(status="active")
    superseded_ids = {pair[0] for pair in state.get("superseded") or []}
    run_claims = [KnowledgeClaim.model_validate(c) for c in state.get("new_claims") or []]
    active_claims = [c for c in existing_claims if c.id not in superseded_ids] + run_claims
    valid_ids = {c.id for c in active_claims}

    groups = _page_groups(active_claims)
    # In incremental mode, only redraft pages touched by new claims (none if nothing new)
    if state.get("mode") == "incremental":
        touched_slugs = {slug for slug, _, _, _ in _page_groups(run_claims)}
        groups = [g for g in groups if g[0] in touched_slugs]

    existing_pages = {p.slug: p for p in await facade.list_pages()}
    drafted: list[dict[str, Any]] = []

    for idx, (slug, kind, title, group_claims) in enumerate(groups, start=1):
        emit_progress(
            say(language, "正在起草页面", "Drafting page"),
            current=idx,
            total=len(groups),
        )
        claim_dicts = [
            {
                "id": c.id,
                "kind": c.kind,
                "subject_key": c.subject_key,
                "statement": c.statement,
                "attributes": c.attributes,
            }
            for c in group_claims
        ]
        out = await structured(
            runtime.context.deps,
            DraftedPageOutput,
            system=draft_page_system_prompt(),
            user=draft_page_user_prompt(slug, title, claim_dicts, language),
            tier="deep",
        )
        verified_ids = [cid for cid in out.claim_ids if cid in valid_ids]
        prev_page = existing_pages.get(slug)
        drafted.append(
            {
                "slug": slug,
                "kind": kind,
                "title": out.title,
                "body_md": out.body_md,
                "claim_ids": verified_ids or [c.id for c in group_claims],
                "before": prev_page.body_md if prev_page else "",
            }
        )

    emit_step("draft_pages", say(language, "起草 Wiki 页面", "Drafting Wiki pages"), "finished")
    return {"draft_pages": drafted}


def _after_draft(state: WikiBuildState) -> str:
    return "review" if (state.get("draft_pages") or []) else "commit"


def review(state: WikiBuildState) -> WikiBuildState:
    """Interrupt node: user approves/rejects/edits drafted pages."""

    language = state.get("language", "en")
    pages = state.get("draft_pages") or []
    items = [
        {
            "id": p["slug"],
            "label": f"{p['title']} ({p['slug']})",
            "before": (p.get("before") or "")[:300] or "(new page)",
            "after": p["body_md"][:500],
        }
        for p in pages
    ]
    decision = ask(
        "approval",
        {
            "title": say(language, "确认更新 Knowledge Wiki", "Confirm Knowledge Wiki updates"),
            "items": items,
            "partial": True,
        },
    )
    return {"review_decision": decision}


async def commit(state: WikiBuildState, runtime: Runtime[RunContext]) -> WikiBuildState:
    language = state.get("language", "en")
    facade = _knowledge(runtime)
    decision = state.get("review_decision") or {}
    pages = state.get("draft_pages") or []
    all_slugs = [p["slug"] for p in pages]
    approved_slugs = (
        all_slugs
        if decision.get("approve_all")
        else [s for s in (decision.get("approved") or []) if s in all_slugs]
    )
    edits = decision.get("edits") or {}

    if pages and not approved_slugs:
        emit_text(say(language, "已取消 Wiki 更新。", "Wiki update cancelled."))
        return {"sync_changes": [], "result": {"status": "rejected", "pages_updated": 0}}

    run_claims = [KnowledgeClaim.model_validate(c) for c in state.get("new_claims") or []]
    if not pages and not run_claims:
        emit_text(
            say(
                language,
                "这次没有发现可以写进 Wiki 的新信息。",
                "Nothing new to add to your Wiki this time.",
            )
        )
        return {"sync_changes": [], "result": {"status": "nothing_new", "pages_updated": 0}}
    superseded = [(pair[0], pair[1]) for pair in state.get("superseded") or []]
    await facade.repo.save_claims(run_claims, superseded)

    to_commit = []
    for p in pages:
        if p["slug"] in approved_slugs:
            body = str(edits.get(p["slug"]) or p["body_md"])
            to_commit.append({**p, "body_md": body})

    saved_pages = await facade.commit_pages(
        to_commit,
        change_note=f"Wiki build ({state.get('mode', 'incremental')})",
        embedding_config=runtime.context.deps.embedding_config,
    )
    emit_card(
        "wiki_diff",
        {
            "pages": [
                {"slug": p.slug, "title": p.title, "version": p.version} for p in saved_pages
            ],
            "claims_added": len(run_claims),
        },
    )
    emit_text(
        say(
            language,
            f"已更新 {len(saved_pages)} 个 Wiki 页面，沉淀 {len(run_claims)} 条事实。",
            f"Updated {len(saved_pages)} Wiki page(s) with {len(run_claims)} new claim(s).",
        )
    )

    # Check if active claims suggest Profile sync
    active = await facade.list_claims(status="active")
    profile = await runtime.context.deps.profile_repo.get_profile()
    profile_dict = profile.model_dump(mode="json") if profile is not None else {}
    changes = propose_profile_sync(active, profile_dict)
    return {
        "sync_changes": [c.model_dump(mode="json") for c in changes],
        "result": {
            "status": "committed",
            "pages_updated": len(saved_pages),
            "claims_added": len(run_claims),
        },
    }


def _after_commit(state: WikiBuildState) -> str:
    return "propose_profile_sync" if (state.get("sync_changes") or []) else END


def propose_profile_sync_node(state: WikiBuildState) -> WikiBuildState:
    """Interrupt node: propose syncing new Wiki skills back to Profile."""

    language = state.get("language", "en")
    changes = state.get("sync_changes") or []
    decision = ask(
        "approval",
        {
            "title": say(
                language,
                "是否将新增技能同步到 Profile？",
                "Sync new Wiki skills to your Profile?",
            ),
            "items": [
                {
                    "id": c["id"],
                    "label": f"{c['section']}: {c['field']}",
                    "before": c.get("before"),
                    "after": c.get("after"),
                }
                for c in changes
            ],
            "partial": True,
        },
    )
    return {"sync_decision": decision}


async def apply_profile_sync(state: WikiBuildState, runtime: Runtime[RunContext]) -> WikiBuildState:
    language = state.get("language", "en")
    changes = state.get("sync_changes") or []
    decision = state.get("sync_decision") or {}
    all_ids = [c["id"] for c in changes]
    approved = (
        all_ids
        if decision.get("approve_all")
        else [cid for cid in (decision.get("approved") or []) if cid in all_ids]
    )
    if not approved:
        return {}

    new_skills = [c["field"] for c in changes if c["id"] in approved and c["section"] == "skills"]
    if not new_skills:
        return {}

    profile_repo = runtime.context.deps.profile_repo
    profile = await profile_repo.get_profile()
    if profile is None:
        return {}
    payload = profile.model_dump(mode="json")
    skills_list = list(payload.get("skills") or [])
    existing = {skill_key(str(entry.get("name") or "")) for entry in skills_list}
    added: list[str] = []
    for name in new_skills:
        key = skill_key(name)
        if key and key not in existing:
            existing.add(key)
            skills_list.append({"name": name})
            added.append(name)
    if not added:
        return {}
    payload["skills"] = skills_list
    new_skills = added
    await profile_repo.save_profile(ProfilePayload.model_validate(payload))
    emit_card("action_result", {"action": "update_profile", "data": {"added_skills": new_skills}})
    emit_text(
        say(
            language,
            f"已将 {len(new_skills)} 项技能同步到 Profile。",
            f"Synced {len(new_skills)} skill(s) to your Profile.",
        )
    )
    return {}


def build() -> StateGraph:
    graph = StateGraph(WikiBuildState, context_schema=RunContext)
    graph.add_node("collect_sources", collect_sources)
    graph.add_node("extract_claims", extract_claims)
    graph.add_node("assess_coverage", assess_coverage_node)
    graph.add_node("ask_user", ask_user)
    graph.add_node("ingest_answers", ingest_answers)
    graph.add_node("draft_pages", draft_pages)
    graph.add_node("review", review)
    graph.add_node("commit", commit)
    graph.add_node("propose_profile_sync", propose_profile_sync_node)
    graph.add_node("apply_profile_sync", apply_profile_sync)

    graph.add_edge(START, "collect_sources")
    graph.add_edge("collect_sources", "extract_claims")
    graph.add_edge("extract_claims", "assess_coverage")
    graph.add_conditional_edges("assess_coverage", _after_coverage, ["ask_user", "draft_pages"])
    graph.add_edge("ask_user", "ingest_answers")
    graph.add_conditional_edges("ingest_answers", _after_ingest, ["extract_claims", "draft_pages"])
    graph.add_conditional_edges("draft_pages", _after_draft, ["review", "commit"])
    graph.add_edge("review", "commit")
    graph.add_conditional_edges("commit", _after_commit, ["propose_profile_sync", END])
    graph.add_edge("propose_profile_sync", "apply_profile_sync")
    graph.add_edge("apply_profile_sync", END)
    return graph
