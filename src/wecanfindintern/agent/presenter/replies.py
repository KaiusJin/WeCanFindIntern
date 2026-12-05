"""Deterministic reply formatters and LLM reply prompt composition."""

from __future__ import annotations

import json
import re
from typing import Any

from wecanfindintern.agent.memory.manager import render_context_sections
from wecanfindintern.agent.memory.models import WorkingContext
from wecanfindintern.agent.presenter.job_reports import (
    analysis_reply,
    comparison_reply,
)

__all__ = [
    "analysis_reply",
    "comparison_reply",
    "format_execution_reply",
]
from wecanfindintern.agent.planner.llm_planner import _context_text
from wecanfindintern.agent.tools import summarize_for_llm


def _tool_result_summary(name: str, result: dict[str, Any]) -> str:
    """Give deep job analyses enough room to support the final Agent answer."""

    limit = 3600 if name == "analyse_job" else 2200
    return summarize_for_llm(result, limit=limit)


def _tool_feedback(name: str, result: dict[str, Any]) -> str:
    """Compact tool result text fed back to the planner next round."""

    feedback = f"{name}: {result.get('summary', '')} | {_tool_result_summary(name, result)}"
    if name == "propose_profile_update":
        payload = (result.get("data") or {}).get("payload")
        if payload is not None:
            feedback += "\npayload: " + json.dumps(payload, ensure_ascii=False)[:4000]
    return feedback


DENY_PATTERNS = re.compile(
    r"^(no|nope|n|deny|reject|cancel|stop|dont|don't|not now|算了|不了|"
    r"拒绝|取消|不要|不|否|停)\b.*$",
    re.IGNORECASE,
)

GENERIC_RECOMMEND_INTENT = re.compile(
    r"^(?:(?:帮我|请|给我)?(?:推荐|找)(?:一些|几个|一下|合适的|适合我的)?"
    r"(?:waterlooworks|滑铁卢|公开)?(?:岗位|职位|工作)|"
    r"(?:please )?(?:recommend|suggest)(?: some)?(?: waterlooworks| public)? "
    r"(?:jobs?|roles?|positions?)(?: for me)?)$",
    re.IGNORECASE,
)

PERSONALIZED_RECOMMEND_INTENT = re.compile(
    r"(?:(?:哪个|哪些|什么).{0,16}(?:岗位|职位|工作).{0,16}(?:最)?适合我|"
    r"(?:最)?适合我.{0,16}(?:岗位|职位|工作)|"
    r"which .{0,24}(?:job|role|position).{0,24}(?:best|fit|suit).{0,16}(?:me|my)|"
    r"best .{0,16}(?:job|role|position).{0,16}(?:for me|for my profile))",
    re.IGNORECASE,
)

ADD_INTO_TRACKER_INTENT = re.compile(
    r"(?is)(?:"
    r"\b(?:add|save|bookmark)\b.{0,80}\b(?:interested|tracker)\b|"
    r"\b(?:interested|tracker)\b.{0,40}\b(?:add|save|bookmark)\b|"
    r"(?:加|添加|加入|放到|放入|收藏).{0,40}(?:interested|感兴趣|追踪)|"
    r"(?:interested|感兴趣|追踪).{0,20}(?:加|添加|加入|放到|放入|收藏)"
    r")"
)

DEICTIC_JOB_REFERENCE = re.compile(
    r"(?i)(?:\b(?:this|that)\s+(?:job|role|position)\b|\bit\b|"
    r"(?:这个|这份|该|那个|那份)(?:工作|岗位|职位)|(?:把|将)?它)"
)

COMPARE_JOBS_INTENT = re.compile(
    r"(?is)(?:\bcompare\b.{0,60}\b(?:jobs?|roles?|positions?)\b|"
    r"\bwhich\b.{0,40}\b(?:job|role|position)\b.{0,40}\b(?:better|best)\b|"
    r"\bwhich\s+(?:one\s+)?(?:is\s+)?(?:better|best)\b|"
    r"(?:比较|对比).{0,40}(?:工作|岗位|职位)|"
    r"(?:哪个|哪份).{0,30}(?:工作|岗位|职位).{0,20}(?:更好|最好|更适合)|"
    r"(?:哪个|哪份)(?:更好|最好|更适合我))"
)

ANALYSE_JOBS_INTENT = re.compile(
    r"(?is)(?:\b(?:analyse|analyze|evaluate|assess|review)\b.{0,60}"
    r"\b(?:jobs?|roles?|positions?|attachments?)\b|"
    r"\b(?:jobs?|roles?|positions?)\b.{0,60}"
    r"(?:fit|suitable|worth applying|strengths?|gaps?|risks?)\b|"
    r"^\s*(?:analyse|analyze|evaluate|assess|review)"
    r"(?:\s+(?:this|these|them|it|attached))?\s*[.!?]?\s*$|"
    r"(?:分析|解析|评估|评价|解读|看看).{0,50}(?:工作|岗位|职位)|"
    r"(?:工作|岗位|职位).{0,40}(?:适合我|值得申请|匹配度|优缺点|优势|缺口|风险)|"
    r"^\s*(?:分析|解析|评估|评价|解读|看看)(?:一下|下|这些?|它们?)?\s*[。！？]?\s*$)"
)



def _response_language(text: str) -> str:
    return "zh" if re.search(r"[\u4e00-\u9fff]", text) else "en"



def _approval_reply(user_message: str) -> str:
    """Deterministic approval copy avoids a redundant model round trip."""

    if re.search(r"[\u4e00-\u9fff]", user_message):
        return "已准备好这项更改，请检查确认内容后选择确认或取消。"
    return "The change is ready. Review the confirmation details, then confirm or cancel."



def _planner_failure_reply(user_message: str) -> str:
    """Public-safe fallback when both the initial and repair outputs are invalid."""

    if re.search(r"[\u4e00-\u9fff]", user_message):
        return "抱歉，我暂时无法完成你的请求。请重试一次或换一种说法；你的数据没有被更改。"
    return (
        "I'm sorry, I couldn't complete that request. Please try again or rephrase it; "
        "your data was not changed."
    )


def _tool_reply_failure(user_message: str) -> str:
    """Fallback when tools ran but the model could not summarize their results."""

    if re.search(r"[\u4e00-\u9fff]", user_message):
        return "我完成了能够执行的步骤，但暂时无法整理最终回复。请重试一次或换一种说法。"
    return (
        "I completed the steps I could, but I couldn't prepare the final response. "
        "Please try again or rephrase your request."
    )



def _compose_prompts(
    *,
    user_message: str,
    tool_summaries: list[str],
    context: dict[str, Any] | None,
    awaiting_approval: bool,
    working_context: WorkingContext | None = None,
    streaming: bool = False,
) -> tuple[str, str]:
    """Shared prompt pair for the JSON and streaming reply composers."""

    output_rule = (
        "Write the reply directly as plain text."
        if streaming
        else 'Output ONLY JSON: {"reply": string}.'
    )
    system_prompt = (
        "You are the AI Agent inside WeCanFindIntern. Use tool results to answer the "
        "user in a friendly way. Be honest about limitations: if a job "
        "description or profile field was missing, say it. Respond in the same language "
        "as the user's message. Never describe or promise UI elements: do NOT say that "
        "results, cards, or lists 'are shown below' or elsewhere — the interface may "
        "render structured results itself, and you cannot know what it shows. Search and "
        "recommendation results are already presented separately as structured job cards. "
        "Do not reproduce a numbered or bulleted job list, and do not repeat every job's "
        "title, company, location, deadline, source, or id. Still write a substantive "
        "answer that explains why the set was selected: discuss Profile skills and stated "
        "preferences actually supported by the tool evidence, recurring fit patterns, "
        "important gaps or unknowns, deadline or eligibility caveats, and practical next "
        "steps. Mention at most one specific role, only when it materially helps the "
        "analysis. Never claim Profile fit when only search filters were used. " + output_rule
    )
    user_prompt = (
        f"Attached jobs context: {_context_text(context)}\n\n"
        + (
            "\n\n".join(render_context_sections(working_context))
            if working_context is not None
            else ""
        )
        + "\n\n"
        f"User message: {user_message}\n\n"
        "Tool results:\n"
        + ("\n".join(f"- {item}" for item in tool_summaries) or "- (none)")
        + (
            "\n\nA confirmation is pending for write actions. Tell the user what will "
            "happen and how to confirm (buttons or 'yes'), or cancel ('no')."
            if awaiting_approval
            else ""
        )
    )
    return system_prompt, user_prompt



def format_execution_reply(tool_name: str, result: dict[str, Any]) -> str:
    """Deterministic confirmation result message (no extra LLM round-trip)."""

    summary = result.get("summary") or "Done."
    data = result.get("data") or {}
    results = data.get("results")
    if isinstance(results, list) and results:
        lines = [summary, ""]
        for item in results[:25]:
            if not isinstance(item, dict):
                continue
            label = item.get("title") or item.get("job_id") or item.get("application_id")
            status = item.get("status", "ok")
            detail = item.get("error") or item.get("stage") or ""
            lines.append(f"- {label}: {status}" + (f" ({detail})" if detail else ""))
        return "\n".join(lines)
    changes = data.get("changes")
    if isinstance(changes, list) and changes:
        lines = [summary, ""]
        for change in changes[:25]:
            section = change.get("section", "")
            field = change.get("field", "")
            old = change.get("old")
            new = change.get("new")
            lines.append(f"- {section}.{field}: {old!r} → {new!r}")
        return "\n".join(lines)
    return summary


