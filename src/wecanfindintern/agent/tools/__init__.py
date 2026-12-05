"""Domain tool registry and public exports for the AI Agent."""

from __future__ import annotations

from typing import Any

from wecanfindintern.agent.catalog import TOOL_CATALOG
from wecanfindintern.agent.contracts import AgentDeps, LlmConfig, ToolError
from wecanfindintern.agent.tools.interview_tools import tool_generate_interview_questions
from wecanfindintern.agent.tools.job_tools import (
    tool_analyse_job,
    tool_compare_jobs,
    tool_get_job_details,
    tool_search_jobs,
)
from wecanfindintern.agent.tools.profile_tools import (
    profile_summary,
    tool_get_profile,
    tool_propose_profile_update,
    tool_update_profile,
)
from wecanfindintern.agent.tools.recommend_tools import tool_recommend_jobs
from wecanfindintern.agent.tools.tracker_tools import (
    tool_add_into_tracker,
    tool_list_tracker,
    tool_remove_from_tracker,
    tool_update_tracker_stage,
)

TOOL_HANDLERS: dict[str, Any] = {
    "get_profile": tool_get_profile,
    "search_jobs": tool_search_jobs,
    "get_job_details": tool_get_job_details,
    "analyse_job": tool_analyse_job,
    "compare_jobs": tool_compare_jobs,
    "list_tracker": tool_list_tracker,
    "recommend_jobs": tool_recommend_jobs,
    "propose_profile_update": tool_propose_profile_update,
    "generate_interview_questions": tool_generate_interview_questions,
    "add_into_tracker": tool_add_into_tracker,
    "update_tracker_stage": tool_update_tracker_stage,
    "remove_from_tracker": tool_remove_from_tracker,
    # Compatibility for approvals created before the tool was generalized.
    "remove_interested": tool_remove_from_tracker,
    "update_profile": tool_update_profile,
}


def is_write_tool(name: str) -> bool:
    for spec in TOOL_CATALOG:
        if spec["name"] == name:
            return bool(spec["mutates"])
    return False


async def run_tool(
    name: str,
    arguments: dict[str, Any],
    deps: AgentDeps,
    *,
    phase: str,
) -> dict[str, Any]:
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        raise ToolError("unknown_tool", f"Unknown tool: {name}")
    return await handler(arguments or {}, deps, phase)


def summarize_for_llm(result: dict[str, Any], limit: int = 2200) -> str:
    """Compact, safe textual summary of a tool result for the reply model."""

    if result.get("for_llm"):
        return str(result["for_llm"])[:limit]

    def text(value: Any, depth: int = 0) -> str:
        if depth > 3:
            return "..."
        if isinstance(value, dict):
            return " ".join(f"{k}={text(v, depth + 1)}" for k, v in value.items())
        if isinstance(value, list):
            return " | ".join(text(v, depth + 1) for v in value[:12])
        return str(value)

    return text(result)[:limit]

__all__ = [
    "AgentDeps",
    "LlmConfig",
    "TOOL_HANDLERS",
    "ToolError",
    "is_write_tool",
    "profile_summary",
    "run_tool",
    "summarize_for_llm",
    "tool_add_into_tracker",
    "tool_analyse_job",
    "tool_compare_jobs",
    "tool_generate_interview_questions",
    "tool_get_job_details",
    "tool_get_profile",
    "tool_list_tracker",
    "tool_propose_profile_update",
    "tool_recommend_jobs",
    "tool_remove_from_tracker",
    "tool_search_jobs",
    "tool_update_profile",
    "tool_update_tracker_stage",
]
