"""Typed interrupts. A node that calls ``ask`` must do nothing else before it:
LangGraph re-runs the node from the top when it resumes."""

from __future__ import annotations

from typing import Any, Literal

from langgraph.types import interrupt

InterruptKind = Literal["questions", "approval", "choice", "scope", "feedback"]


def ask(kind: InterruptKind, payload: dict[str, Any]) -> dict[str, Any]:
    value = interrupt({"kind": kind, "payload": payload})
    return value if isinstance(value, dict) else {"value": value}
