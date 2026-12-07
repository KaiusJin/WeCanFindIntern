"""Actions the conversation can run. Read actions return cards; writes that
need approval and long flows hand off to a workflow."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from wecanfindintern.agent.contracts import ToolError
from wecanfindintern.agent.models import (
    AddIntoTrackerArgs,
    AnalyseJobArgs,
    CompareJobsArgs,
    GenerateInterviewQuestionsArgs,
    GetJobDetailsArgs,
    JobReference,
    ListTrackerArgs,
    RecommendJobsArgs,
    RemoveTrackerArgs,
    SearchJobsArgs,
    UpdateTrackerStageArgs,
)
from wecanfindintern.agent.presenter.job_reports import analysis_reply, comparison_reply
from wecanfindintern.agent.presenter.replies import format_execution_reply
from wecanfindintern.agent.runtime.context import RunContext
from wecanfindintern.agent.runtime.driver import WorkflowDriver, WorkflowOutcome
from wecanfindintern.agent.runtime.events import TurnSink, card_event
from wecanfindintern.agent.tools import run_tool, summarize_for_llm
from wecanfindintern.recommendations.scoped import SearchScope

JOB_CARD_FIELDS = (
    "source",
    "job_id",
    "title",
    "company",
    "location",
    "work_mode",
    "opportunity_type",
    "date_posted",
    "application_deadline",
    "application_url",
    "salary_text",
    "match_score",
    "fit_score",
    "matched_skills",
    "reasons",
    "band",
    "exploration",
)


def job_card_item(job: dict[str, Any]) -> dict[str, Any]:
    item = {key: job.get(key) for key in JOB_CARD_FIELDS if job.get(key) not in (None, [], "")}
    item.setdefault("source", "public")
    return item


@dataclass(slots=True)
class ActionInput:
    ctx: RunContext
    sink: TurnSink
    driver: WorkflowDriver
    user_message: str


@dataclass(slots=True)
class ActionOutcome:
    summary: str
    direct_reply: str | None = None
    workflow: WorkflowOutcome | None = None
    jobs: list[dict[str, Any]] = field(default_factory=list)

    @property
    def stops_turn(self) -> bool:
        return self.workflow is not None


Handler = Callable[[ActionInput, dict[str, Any]], Awaitable[ActionOutcome]]


@dataclass(frozen=True, slots=True)
class ActionSpec:
    name: str
    description: str
    args_model: type[BaseModel] | None
    handler: Handler

    def schema(self) -> dict[str, Any]:
        if self.args_model is None:
            return {"type": "object", "properties": {}}
        return self.args_model.model_json_schema()


async def _card(inp: ActionInput, kind: str, data: dict[str, Any], title: str | None = None):
    await inp.sink.emit(card_event(kind, data, title=title))


def _for_llm(name: str, result: dict[str, Any]) -> str:
    limit = 3600 if name == "analyse_job" else 2200
    return f"{name}: {result.get('summary', '')} | {summarize_for_llm(result, limit=limit)}"


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


async def _search_jobs(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    result = await run_tool("search_jobs", args, inp.ctx.deps, phase="plan")
    data = result.get("data") or {}
    items = [
        job_card_item(job) for source in ("waterloo_work", "public") for job in data.get(source, [])
    ]
    await _card(inp, "jobs", {"items": items, "mode": "search", "query": args})
    return ActionOutcome(summary=_for_llm("search_jobs", result), jobs=items)


async def _job_details(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    result = await run_tool("get_job_details", args, inp.ctx.deps, phase="plan")
    job = result.get("data") or {}
    item = job_card_item(job)
    await _card(inp, "job_detail", {"job": item, "description": job.get("description")})
    return ActionOutcome(summary=_for_llm("get_job_details", result), jobs=[item])


async def _analyse_job(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    args = {**args, "response_language": inp.ctx.language}
    result = await run_tool("analyse_job", args, inp.ctx.deps, phase="plan")
    analysis = (result.get("data") or {}).get("analysis") or {}
    job = job_card_item({**analysis, "source": analysis.get("source") or args["job"].get("source")})
    await _card(inp, "job_analysis", {"job": job, "analysis": analysis})
    return ActionOutcome(
        summary=_for_llm("analyse_job", result),
        direct_reply=analysis_reply([result], inp.user_message),
        jobs=[job],
    )


async def _compare_jobs(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    result = await run_tool("compare_jobs", args, inp.ctx.deps, phase="plan")
    data = result.get("data") or {}
    ranked = [job_card_item(row) for row in data.get("ranked_jobs", [])]
    await _card(inp, "comparison", {**data, "jobs": ranked})
    return ActionOutcome(
        summary=_for_llm("compare_jobs", result),
        direct_reply=comparison_reply(result, inp.user_message),
        jobs=ranked,
    )


async def _recommend_jobs(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    result = await run_tool("recommend_jobs", args, inp.ctx.deps, phase="plan")
    data = result.get("data") or {}
    items = [job_card_item(job) for job in data.get("recommendations", [])]
    await _card(
        inp,
        "jobs",
        {"items": items, "mode": "recommend", "request_id": data.get("request_id")},
    )
    return ActionOutcome(summary=_for_llm("recommend_jobs", result), jobs=items)


async def _list_tracker(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    result = await run_tool("list_tracker", args, inp.ctx.deps, phase="plan")
    await _card(inp, "tracker", result.get("data") or {})
    return ActionOutcome(summary=_for_llm("list_tracker", result))


async def _tracker_write(name: str, inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    result = await run_tool(name, args, inp.ctx.deps, phase="plan")
    await _card(inp, "action_result", {"action": name, "data": result.get("data") or {}})
    return ActionOutcome(
        summary=_for_llm(name, result),
        direct_reply=format_execution_reply(name, result, inp.ctx.language),
    )


async def _add_to_tracker(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    return await _tracker_write("add_into_tracker", inp, args)


async def _update_tracker_stage(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    return await _tracker_write("update_tracker_stage", inp, args)


async def _confirm(inp: ActionInput, action: str, arguments: dict[str, Any]) -> ActionOutcome:
    outcome = await inp.driver.start(
        inp.ctx, "confirm_action", {"action": action, "arguments": arguments}, inp.sink
    )
    return ActionOutcome(summary=f"{action}: {outcome.status}", workflow=outcome)


async def _remove_from_tracker(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    return await _confirm(inp, "remove_from_tracker", args)


class UpdateProfileRequest(BaseModel):
    request: str = Field(
        ..., min_length=1, max_length=2000, description="What to change, in the user's words."
    )


async def _update_profile(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    draft = await run_tool("propose_profile_update", args, inp.ctx.deps, phase="plan")
    payload = (draft.get("data") or {}).get("payload")
    if not isinstance(payload, dict):
        raise ToolError("llm_invalid_output", "The model did not return a Profile draft.")
    return await _confirm(inp, "update_profile", {"payload": payload})


async def _interview_questions(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    result = await run_tool("generate_interview_questions", args, inp.ctx.deps, phase="plan")
    await _card(inp, "interview_questions", result.get("data") or {})
    return ActionOutcome(summary=_for_llm("generate_interview_questions", result))


async def _get_profile(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    result = await run_tool("get_profile", args, inp.ctx.deps, phase="plan")
    return ActionOutcome(summary=_for_llm("get_profile", result))


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


class UpdateWikiArgs(BaseModel):
    mode: Literal["incremental", "full"] = Field(
        default="incremental",
        description="'full' rebuilds from the whole Profile; 'incremental' adds what was said.",
    )
    user_text: str = Field(
        default="", max_length=6000, description="The facts to add, in the user's words."
    )


async def _update_wiki(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    mode = "full" if args.get("mode") == "full" else "incremental"
    user_text = str(args.get("user_text") or inp.user_message)
    outcome = await inp.driver.start(
        inp.ctx,
        "wiki_build",
        {"mode": mode, "user_text": user_text},
        inp.sink,
    )
    return ActionOutcome(summary=f"wiki_build ({mode}): {outcome.status}", workflow=outcome)


class AnalyzeGapArgs(BaseModel):
    job_refs: list[JobReference] = Field(
        default_factory=list,
        max_length=20,
        description="Known jobs to compare against. Leave empty to use role_family.",
    )
    role_family: str = Field(
        default="",
        max_length=120,
        description="Target role in words, e.g. 'data scientist intern', when no job is given.",
    )
    only_gap: bool = Field(
        default=False, description="True for the gap report only, without a weekly plan."
    )

    @model_validator(mode="after")
    def needs_target(self) -> AnalyzeGapArgs:
        if not self.job_refs and not self.role_family.strip():
            raise ValueError("Give job_refs or role_family.")
        return self


class PlanCheckinArgs(BaseModel):
    plan_id: str = Field(default="", description="Leave empty for the active plan.")
    week_index: int | None = Field(
        default=None, ge=1, le=52, description="Leave empty for the current week."
    )


async def _analyze_gap(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    outcome = await inp.driver.start(inp.ctx, "gap_plan", args, inp.sink)
    return ActionOutcome(summary=f"gap_plan: {outcome.status}", workflow=outcome)


async def _plan_checkin(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    outcome = await inp.driver.start(inp.ctx, "plan_checkin", args, inp.sink)
    return ActionOutcome(summary=f"plan_checkin: {outcome.status}", workflow=outcome)


class ScopedRecommendArgs(BaseModel):
    message_scope: SearchScope = Field(
        default_factory=SearchScope, description="Hard limits the user stated."
    )
    inferred_scope: bool = Field(
        default=False,
        description="True if you guessed part of the scope; the user confirms it first.",
    )
    limit: int = Field(default=8, ge=1, le=20)


async def _scoped_recommend(inp: ActionInput, args: dict[str, Any]) -> ActionOutcome:
    outcome = await inp.driver.start(inp.ctx, "scoped_recommend", args, inp.sink)
    return ActionOutcome(summary=f"scoped_recommend: {outcome.status}", workflow=outcome)


_BASE_ACTIONS: list[ActionSpec] = [
    ActionSpec(
        "search_jobs",
        "Find jobs in the public library and WaterlooWorks by keywords, company, location, "
        "work mode or skill. Default for any 'find / search / look for / 找 / 搜' request, "
        "however many filters it has. Use recommend_jobs when the user asks what suits them.",
        SearchJobsArgs,
        _search_jobs,
    ),
    ActionSpec(
        "job_details",
        "Load the full description of one known job.",
        GetJobDetailsArgs,
        _job_details,
    ),
    ActionSpec(
        "analyse_job",
        "Deep analysis of one job's description against the user's background: "
        "requirements, evidence, gaps, risks, and whether to apply.",
        AnalyseJobArgs,
        _analyse_job,
    ),
    ActionSpec(
        "compare_jobs",
        "Compare 2 to 5 known jobs and pick the best fit.",
        CompareJobsArgs,
        _compare_jobs,
    ),
    ActionSpec(
        "recommend_jobs",
        "One-shot list of jobs that suit the user (Profile, Wiki and learned feedback), "
        "optionally filtered by roles, locations or work modes. "
        "Default choice for 'recommend me jobs'.",
        RecommendJobsArgs,
        _recommend_jobs,
    ),
    ActionSpec("list_tracker", "List Tracker records.", ListTrackerArgs, _list_tracker),
    ActionSpec(
        "add_to_tracker",
        "Add known jobs to the Tracker at the Interested stage (runs immediately).",
        AddIntoTrackerArgs,
        _add_to_tracker,
    ),
    ActionSpec(
        "update_tracker_stage",
        "Move Tracker records to another stage (runs immediately).",
        UpdateTrackerStageArgs,
        _update_tracker_stage,
    ),
    ActionSpec(
        "remove_from_tracker",
        "Remove Tracker records; the user confirms first.",
        RemoveTrackerArgs,
        _remove_from_tracker,
    ),
    ActionSpec(
        "update_profile",
        "Change the user's resume Profile fields (contact info, education, work entries, "
        "skills); a diff is shown for confirmation first.",
        UpdateProfileRequest,
        _update_profile,
    ),
    ActionSpec(
        "interview_questions",
        "Generate mock interview questions for one known job or a pasted description.",
        GenerateInterviewQuestionsArgs,
        _interview_questions,
    ),
    ActionSpec("get_profile", "Read the user's resume Profile.", None, _get_profile),
    ActionSpec(
        "update_wiki",
        "Update the user's personal Knowledge Wiki from their self-description, background, "
        "projects, skills, or goals (incremental or full rebuild).",
        UpdateWikiArgs,
        _update_wiki,
    ),
    ActionSpec(
        "analyze_gap",
        "Run a skill gap analysis for specific job(s) or a role family, and optionally build "
        "a weekly growth plan.",
        AnalyzeGapArgs,
        _analyze_gap,
    ),
    ActionSpec(
        "plan_checkin",
        "Run a weekly check-in on an active growth plan to review progress and replan.",
        PlanCheckinArgs,
        _plan_checkin,
    ),
    ActionSpec(
        "scoped_recommend",
        "Multi-round recommendations the user refines with more-like / less-like feedback, "
        "strictly inside limits they insist on. Use only when the user asks for "
        "recommendations AND wants to iterate or pick over several rounds (e.g. '多轮挑一挑', "
        "'keep refining', 'show me more like this'). Not for plain searches.",
        ScopedRecommendArgs,
        _scoped_recommend,
    ),
]

_EXTRA_ACTIONS: list[ActionSpec] = []


def register_action(spec: ActionSpec) -> None:
    """Contexts added later (Wiki, growth, feedback) register their actions here."""

    global _EXTRA_ACTIONS
    _EXTRA_ACTIONS = [item for item in _EXTRA_ACTIONS if item.name != spec.name] + [spec]


def action_registry() -> dict[str, ActionSpec]:
    registry = {spec.name: spec for spec in _BASE_ACTIONS}
    registry.update({spec.name: spec for spec in _EXTRA_ACTIONS})
    return registry


def render_action_catalog() -> str:
    lines = []
    for spec in action_registry().values():
        lines.append(
            f"- {spec.name}: {spec.description}\n  arguments schema: "
            + json.dumps(spec.schema(), ensure_ascii=False, separators=(",", ":"))
        )
    return "\n".join(lines)


async def run_action(inp: ActionInput, name: str, arguments: dict[str, Any]) -> ActionOutcome:
    spec = action_registry().get(name)
    if spec is None:
        raise ToolError("unknown_action", f"Unknown action: {name}")
    if spec.args_model is not None:
        try:
            arguments = spec.args_model.model_validate(arguments or {}).model_dump(mode="json")
        except Exception as error:
            raise ToolError("invalid_arguments", f"{name}: {str(error)[:400]}") from error
    return await spec.handler(inp, arguments)
