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
) -> tuple[str, str]:
    """Build the system and user prompt pair for the streaming reply composer."""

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
        "analysis. Never claim Profile fit when only search filters were used. "
        "Write the reply directly as plain text."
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


