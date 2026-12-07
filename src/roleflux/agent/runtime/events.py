"""Turn events: the protocol between the runtime and the UI.

Workflow nodes emit through LangGraph's stream writer (``emit``); the
conversation layer emits through a ``TurnSink``. Both produce the same event
dictionaries, documented in dev_docs/agent-v2-design.md §2.7.
"""

from __future__ import annotations

import re
from typing import Any, Protocol

from langgraph.config import get_stream_writer


class TurnSink(Protocol):
    async def emit(self, event: dict[str, Any]) -> None: ...


def step_event(node: str, label: str, status: str = "started") -> dict[str, Any]:
    return {"type": "step", "node": node, "label": label, "status": status}


def progress_event(
    message: str, current: int | None = None, total: int | None = None
) -> dict[str, Any]:
    return {"type": "progress", "message": message, "current": current, "total": total}


def card_event(kind: str, data: dict[str, Any], *, title: str | None = None) -> dict[str, Any]:
    card: dict[str, Any] = {"kind": kind, "data": data}
    if title:
        card["title"] = title
    return {"type": "card", "card": card}


def text_event(text: str) -> dict[str, Any]:
    return {"type": "text_delta", "delta": text}


def emit(event: dict[str, Any]) -> None:
    """Send an event from inside a LangGraph node (no-op outside a graph run)."""

    try:
        writer = get_stream_writer()
    except Exception:  # pragma: no cover - called outside a runnable context
        return
    writer(event)


def emit_step(node: str, label: str, status: str = "started") -> None:
    emit(step_event(node, label, status))


def emit_progress(message: str, current: int | None = None, total: int | None = None) -> None:
    emit(progress_event(message, current, total))


def emit_card(kind: str, data: dict[str, Any], *, title: str | None = None) -> None:
    emit(card_event(kind, data, title=title))


def emit_text(text: str) -> None:
    if text:
        emit(text_event(text))


def language_of(text: str) -> str:
    return "zh" if re.search(r"[一-鿿]", text or "") else "en"


def say(language: str, zh: str, en: str) -> str:
    return zh if language == "zh" else en
