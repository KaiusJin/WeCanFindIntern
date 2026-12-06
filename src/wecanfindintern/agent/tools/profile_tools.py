"""Profile read and update tools for the AI Agent."""

from __future__ import annotations

from typing import Any

from wecanfindintern.agent.contracts import AgentDeps, ToolError
from wecanfindintern.agent.models import ProposeProfileUpdateArgs, UpdateProfileArgs
from wecanfindintern.profile.domain.merge import (
    basics_diff as _basics_diff,
)
from wecanfindintern.profile.domain.merge import (
    merge_profile as _merge_profile,
)
from wecanfindintern.profile.domain.merge import (
    section_diff as _section_diff,
)
from wecanfindintern.profile.models import ProfilePayload, UserProfile


def profile_summary(profile: UserProfile) -> dict[str, Any]:
    return {
        "basics": profile.basics.model_dump(),
        "completion_percent": profile.completion_percent,
        "education": [
            {
                "institution": entry.institution,
                "degree": entry.degree,
                "major": entry.major,
                "graduation_year": entry.graduation_year,
                "expected_graduation": entry.expected_graduation,
            }
            for entry in profile.education
        ],
        "work_experience": [
            {"company": entry.company, "title": entry.title, "is_current": entry.is_current}
            for entry in profile.work_experience
        ],
        "projects": [
            {"name": entry.name, "skills": entry.skills[:20]} for entry in profile.projects
        ],
        "skills": [entry.name for entry in profile.skills][:100],
        "certifications": [entry.name for entry in profile.certifications],
        "languages": [entry.name for entry in profile.languages],
        "awards": [entry.title for entry in profile.awards],
    }


# ---------------------------------------------------------------------------
# Read tools
# ---------------------------------------------------------------------------



async def tool_get_profile(args: dict[str, Any], deps: AgentDeps, phase: str) -> dict[str, Any]:
    profile = await deps.profile_repo.get_profile()
    summary = profile_summary(profile)
    return {
        "ok": True,
        "data": summary,
        "used": ["profile"],
        "summary": (
            f"Profile loaded: {summary['basics'].get('full_name') or 'no name'}, "
            f"{len(summary['skills'])} skills, {len(summary['education'])} education entries, "
            f"{len(summary['work_experience'])} work entries, "
            f"{profile.completion_percent}% complete."
        ),
    }


async def tool_update_profile(args: dict[str, Any], deps: AgentDeps, phase: str) -> dict[str, Any]:
    parsed = UpdateProfileArgs.model_validate(args)
    tolerated_meta = {"id", "completion_percent", "created_at", "updated_at"}
    try:
        payload_data = {
            key: value for key, value in parsed.payload.items() if key not in tolerated_meta
        }
        proposed = ProfilePayload.model_validate(payload_data)
    except Exception as error:
        raise ToolError("invalid_profile", f"Invalid profile payload: {error}") from error
    unknown_keys = set(payload_data) - set(ProfilePayload.model_fields)
    if unknown_keys:
        raise ToolError(
            "invalid_profile",
            "Unknown profile payload keys: "
            + ", ".join(sorted(unknown_keys))
            + ". Contact fields like email and city belong under 'basics'.",
        )
    if not proposed.model_fields_set:
        raise ToolError(
            "invalid_profile",
            "The profile payload is empty or has an invalid structure.",
        )
    current = await deps.profile_repo.get_profile()
    merged = _merge_profile(current, proposed)
    changes = _basics_diff(current, merged) + _section_diff(current, merged)
    preview = {
        "action": "update_profile",
        "changes": changes,
        "change_count": len(changes),
    }
    if phase == "plan":
        if not changes:
            return {
                "ok": True,
                "data": {"changes": [], "message": "No profile changes were detected."},
                "used": ["profile"],
                "summary": "No profile changes were detected.",
            }
        return {
            "ok": True,
            "requires_approval": True,
            "preview": preview,
            "summary": f"Profile update would change {len(changes)} field(s).",
        }
    saved = await deps.profile_repo.save_profile(merged)
    return {
        "ok": True,
        "data": {
            "changes": changes,
            "completion_percent": saved.completion_percent,
        },
        "summary": (
            f"Profile saved with {len(changes)} change(s); "
            f"completion now {saved.completion_percent}%."
        ),
    }


async def tool_propose_profile_update(
    args: dict[str, Any], deps: AgentDeps, phase: str
) -> dict[str, Any]:
    """Draft Profile changes from the user's request using the configured LLM."""

    import asyncio

    parsed = ProposeProfileUpdateArgs.model_validate(args)
    profile = await deps.profile_repo.get_profile()
    from wecanfindintern.llm.gateway import complete_json, json_response_format

    if deps.llm_config is None:
        raise ToolError("llm_config_missing", "AI model configuration is required.")
    try:
        result = await asyncio.to_thread(
            complete_json,
            provider=deps.llm_config.provider,
            model_name=deps.llm_config.model_name,
            api_key=deps.llm_config.api_key,
            api_base=deps.llm_config.api_base,
            response_format=json_response_format(deps.llm_config.provider),
            system_prompt=(
                "You draft structured Profile changes for a job-seeker workspace. "
                'Output JSON only: {"changes": [{"section", "field", "old_value", '
                '"new_value", "evidence", "confidence"}], "payload": <full profile.v1 '
                "payload with the proposed changes applied>}. Keep the payload schema exactly "
                "profile.v1. Never invent personal facts without evidence; when the user's "
                "request is unsupported by the current profile, leave fields unchanged and "
                "list them in changes with confidence 0."
            ),
            user_prompt=(
                f"User request: {parsed.request}\n\n"
                f"Current profile JSON:\n{profile.model_dump_json(indent=2)}"
            ),
        )
        data = result.data
    except Exception as error:
        raise ToolError("llm_failed", f"Profile draft failed: {error}") from error

    changes = data.get("changes", []) if isinstance(data, dict) else []
    payload = data.get("payload")
    try:
        ProfilePayload.model_validate(payload)
    except Exception as error:
        raise ToolError("invalid_profile", f"LLM returned an invalid profile: {error}") from error
    return {
        "ok": True,
        "data": {
            "changes": changes,
            "payload": payload,
            "note": "This is a draft. Ask the agent to save it to apply changes.",
        },
        "used": ["profile"],
        "summary": (f"Drafted {len(changes)} profile change(s); review before saving."),
    }


