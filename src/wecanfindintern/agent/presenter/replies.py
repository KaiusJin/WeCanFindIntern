"""Deterministic reply formatters (no model round trip)."""

from __future__ import annotations

from typing import Any

from wecanfindintern.agent.presenter.job_reports import analysis_reply, comparison_reply

__all__ = ["analysis_reply", "comparison_reply", "format_execution_reply"]


def format_execution_reply(tool_name: str, result: dict[str, Any]) -> str:
    """Summarize a write action's result."""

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
            lines.append(f"- {section}.{field}: {change.get('old')!r} → {change.get('new')!r}")
        return "\n".join(lines)
    return summary
