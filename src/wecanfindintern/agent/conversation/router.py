"""Turn routing: deterministic rules first, then a structured LLM plan."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from wecanfindintern.agent.conversation.actions import render_action_catalog

APPROVE = re.compile(
    r"^\s*(yes|yeah|yep|y|confirm|confirmed|approve|go ahead|do it|ok|okay|sure|fine|"
    r"continue|执行|确认|同意|批准|好的|好|是|可以|继续)\b",
    re.IGNORECASE,
)
DENY = re.compile(
    r"^\s*(no|nope|n|deny|reject|cancel|stop|don't|dont|not now|算了|不了|拒绝|取消|不要|不|否|停)",
    re.IGNORECASE,
)
COMPARE = re.compile(
    r"(?is)(?:\bcompare\b|\bwhich\b.{0,40}\b(?:better|best)\b|比较|对比|"
    r"(?:哪个|哪份).{0,30}(?:更好|最好|更适合))"
)
ANALYSE = re.compile(
    r"(?is)(?:\b(?:analyse|analyze|evaluate|assess|review)\b|"
    r"(?:fit|suitable|worth applying|gaps?|risks?)\b|"
    r"分析|解析|评估|评价|解读|适合我|值得申请|匹配度|缺口)"
)
ADD_TRACKER = re.compile(
    r"(?is)(?:\b(?:add|save|bookmark)\b.{0,80}\b(?:interested|tracker)\b|"
    r"(?:加|添加|加入|放到|放入|收藏).{0,40}(?:interested|感兴趣|追踪|tracker))"
)


def is_short_answer(text: str, pattern: re.Pattern[str]) -> bool:
    return len(text.strip()) <= 40 and bool(pattern.search(text))


class PlanStep(BaseModel):
    action: str = Field(description="One action name from the catalog.")
    arguments: dict[str, Any] = Field(default_factory=dict)


class TurnPlan(BaseModel):
    workflow_action: Literal["answer", "cancel", "none"] = Field(
        default="none",
        description=(
            "Only when a workflow is waiting: 'answer' if the message answers its "
            "question, 'cancel' if the user abandons it, else 'none'."
        ),
    )
    steps: list[PlanStep] = Field(default_factory=list, max_length=4)
    reply: str = Field(
        default="",
        description="Reply text when no action is needed (or a question to clarify).",
    )
    needs_more: bool = Field(
        default=False,
        description="True if more actions are needed after seeing these steps' results.",
    )


def attached_references(attached: list[dict[str, Any]]) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for job in attached:
        key = (str(job.get("source") or "public"), str(job.get("id")))
        if key[1] and key not in seen:
            seen.add(key)
            refs.append({"source": key[0], "job_id": key[1]})
    return refs


def fast_route(
    text: str, attached: list[dict[str, Any]], waiting: dict[str, Any] | None
) -> TurnPlan | None:
    """Rules for unambiguous messages; ``None`` means ask the model."""

    if waiting and waiting.get("kind") == "approval":
        if is_short_answer(text, DENY):
            return TurnPlan(workflow_action="cancel")
        if is_short_answer(text, APPROVE):
            return TurnPlan(workflow_action="answer")
    refs = attached_references(attached)
    if not refs or waiting:
        return None
    if len(refs) >= 2 and COMPARE.search(text):
        return TurnPlan(steps=[PlanStep(action="compare_jobs", arguments={"jobs": refs})])
    if ADD_TRACKER.search(text):
        return TurnPlan(steps=[PlanStep(action="add_to_tracker", arguments={"jobs": refs})])
    if ANALYSE.search(text):
        return TurnPlan(
            steps=[PlanStep(action="analyse_job", arguments={"job": ref}) for ref in refs[:4]]
        )
    return None


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9+#]{3,}", text.lower())}


def named_jobs(text: str, known: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Known jobs whose company the message names, one per company, in message order.

    Among several jobs from one company, the one whose title shares the most words
    with the message wins (e.g. "the Bree backend co-op" over Bree's product co-op).
    """

    lowered = text.lower()
    message_words = _words(text)
    by_company: dict[str, list[dict[str, Any]]] = {}
    for job in known:
        company = str(job.get("company") or "").strip()
        if len(company) >= 2 and job.get("job_id") and company.lower() in lowered:
            by_company.setdefault(company.lower(), []).append(job)
    picked: list[tuple[int, dict[str, str]]] = []
    for company, jobs in by_company.items():
        best = max(jobs, key=lambda job: len(_words(str(job.get("title") or "")) & message_words))
        ref = {"source": str(best.get("source") or "public"), "job_id": str(best["job_id"])}
        picked.append((lowered.index(company), ref))
    return [ref for _, ref in sorted(picked, key=lambda item: item[0])]


def route_named_jobs(text: str, known: list[dict[str, Any]]) -> TurnPlan | None:
    """Analyse / compare / add requests that name companies of jobs already shown."""

    refs = named_jobs(text, known)
    if not refs:
        return None
    if len(refs) >= 2 and COMPARE.search(text):
        return TurnPlan(steps=[PlanStep(action="compare_jobs", arguments={"jobs": refs[:5]})])
    if ADD_TRACKER.search(text):
        return TurnPlan(steps=[PlanStep(action="add_to_tracker", arguments={"jobs": refs})])
    if len(refs) == 1 and ANALYSE.search(text) and not COMPARE.search(text):
        return TurnPlan(steps=[PlanStep(action="analyse_job", arguments={"job": refs[0]})])
    return None


def router_system_prompt() -> str:
    return (
        "You route messages for the AI Agent of WeCanFindIntern, an internship search "
        "app. Decide which actions to run for the user's latest message.\n"
        "Rules:\n"
        "- Use only the actions below, with arguments matching their schema.\n"
        "- Refer to jobs only by source and job_id copied exactly from 'Known jobs'. "
        "If the user means a job that is not listed, search first.\n"
        "- Never show job_id values to the user or ask the user for one. When several known "
        "jobs fit the user's words, use the first one listed.\n"
        "- Independent steps go in one round; set needs_more only when a later step "
        "depends on results you have not seen.\n"
        "- For small talk, advice from what you already know, or when the request is "
        "unclear, return no steps and write the reply (ask one short question if unclear).\n"
        "- Removing tracker records and changing the Profile show their own approval "
        "card: run the action right away and never ask for confirmation in your reply.\n"
        "- Never invent results; never claim an action ran.\n"
        "- If a workflow is waiting, decide whether the message answers it.\n\n"
        "Actions:\n" + render_action_catalog()
    )


def router_user_prompt(
    *,
    message: str,
    memory_text: str,
    known_jobs_text: str,
    attached_text: str,
    waiting_text: str,
    done_text: str,
) -> str:
    return (
        f"{memory_text}\n\n"
        f"Known jobs:\n{known_jobs_text}\n\n"
        f"Attached to this message:\n{attached_text}\n\n"
        f"Waiting workflow: {waiting_text}\n\n"
        f"Actions already run this turn:\n{done_text}\n\n"
        f"User message: {message}"
    )
