"""Final reply for a turn: deterministic when possible, else a streamed LLM answer."""

from __future__ import annotations

import logging
from typing import Any

from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.agent.runtime.events import TurnSink, text_event
from wecanfindintern.agent.runtime.llm import tier_config
from wecanfindintern.llm.gateway import async_stream_text

logger = logging.getLogger(__name__)

REPLY_SYSTEM = (
    "You are the AI Agent inside WeCanFindIntern. Answer the user's latest message from "
    "the action results below, in the user's language, as plain text.\n"
    "- Open with the direct answer in one sentence (for a search: how many jobs matched "
    "and what they have in common).\n"
    "- Job results are already shown as cards: do not list them. Name at most two roles, "
    "only when that helps (for example the closest match).\n"
    "- Then at most three short points the user can act on. Mention missing data only "
    "when it changes what the user should do.\n"
    "- Speak about fit with the user's background only when the results contain Profile, "
    "Wiki or match data; otherwise say nothing about fit.\n"
    "- Never invent facts, never claim an action ran that did not, never describe the "
    "interface. Keep it under 120 words (about 200 Chinese characters)."
)


def render_attached(attached: list[dict[str, Any]]) -> str:
    if not attached:
        return "(none)"
    rendered = []
    for index, job in enumerate(attached[:5], start=1):
        parts = [f"{index}. source={job.get('source', 'public')} job_id={job.get('id')}"]
        for key in ("title", "company", "location", "work_mode", "application_deadline"):
            if job.get(key):
                parts.append(f"{key}: {job[key]}")
        if job.get("jd"):
            parts.append(f"description: {str(job['jd'])[:6000]}")
        rendered.append(" | ".join(parts))
    return "\n".join(rendered)


async def stream_reply(
    deps: AgentDeps,
    sink: TurnSink,
    *,
    message: str,
    memory_text: str,
    attached_text: str,
    summaries: list[str],
    fallback: str,
) -> str:
    """Stream the composed reply into the sink; return the full text."""

    config = tier_config(deps, "fast")
    user_prompt = (
        f"{memory_text}\n\nAttached jobs:\n{attached_text}\n\n"
        f"User message: {message}\n\nAction results:\n"
        + ("\n".join(f"- {item}" for item in summaries) or "- (none)")
    )
    chunks: list[str] = []
    try:
        async for piece in async_stream_text(
            provider=config.provider,
            model_name=config.model_name,
            api_key=config.api_key,
            api_base=config.api_base,
            system_prompt=REPLY_SYSTEM,
            user_prompt=user_prompt,
        ):
            chunks.append(piece)
            await sink.emit(text_event(piece))
    except Exception as error:
        if not chunks and not fallback:
            raise
        logger.warning("Reply stream failed: %s", error)
    text = "".join(chunks).strip()
    if not text and fallback:
        await sink.emit(text_event(fallback))
        return fallback
    return text
