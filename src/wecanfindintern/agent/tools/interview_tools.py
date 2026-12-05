"""Mock interview question generation tool for the AI Agent."""

from __future__ import annotations

import asyncio
from typing import Any

from wecanfindintern.agent.contracts import AgentDeps, ToolError
from wecanfindintern.agent.job_access import resolve_job as _resolve_job
from wecanfindintern.agent.models import GenerateInterviewQuestionsArgs, JobReference
from wecanfindintern.profile.domain.projections import profile_resume_text


async def tool_generate_interview_questions(
    args: dict[str, Any], deps: AgentDeps, phase: str
) -> dict[str, Any]:
    """Generate mock interview questions for one job or a raw description."""

    from wecanfindintern.interview.service import generate_interview_questions

    parsed = GenerateInterviewQuestionsArgs.model_validate(args)
    if deps.llm_config is None:
        raise ToolError("llm_config_missing", "AI model configuration is required.")
    description = (parsed.job_description or "").strip()
    resolved_label = "the provided description"
    if not description:
        if not parsed.job_id:
            raise ToolError(
                "invalid_arguments",
                "Provide job_id (resolved via search_jobs/get_job_details) or a job_description.",
            )
        job = await _resolve_job(JobReference(job_id=parsed.job_id, source=parsed.source), deps)
        if job is None:
            raise ToolError("job_not_found", f"Job {parsed.source}:{parsed.job_id} was not found.")
        description = job.get("description") or ""
        resolved_label = f"{job.get('title') or 'the job'} at {job.get('company') or 'unknown'}"
        if not description:
            raise ToolError(
                "description_missing",
                f"{resolved_label} has no stored job description to derive questions from.",
            )
    profile = await deps.profile_repo.get_profile()
    resume_text = profile_resume_text(profile)
    if not resume_text:
        raise ToolError(
            "profile_missing",
            "Interview questions need candidate context, but the Profile is empty. "
            "Ask the user to fill their Profile first.",
        )
    try:
        response = await asyncio.to_thread(
            generate_interview_questions,
            job_description=description,
            resume_text=resume_text,
            provider=deps.llm_config.provider,
            model_name=deps.llm_config.model_name,
            api_key=deps.llm_config.api_key,
            api_base=deps.llm_config.api_base,
        )
    except Exception as error:  # pragma: no cover - defensive
        raise ToolError("llm_failed", f"Interview question generation failed: {error}") from error
    if not response.ok:
        raise ToolError("llm_failed", response.error or "Interview question generation failed.")
    questions = [question.model_dump(mode="json") for question in response.questions]
    return {
        "ok": True,
        "data": {"questions": questions, "job": resolved_label},
        "used": [parsed.source if parsed.job_id else "description"],
        "summary": (f"Generated {len(questions)} mock interview question(s) for {resolved_label}."),
        "for_llm": "\n".join(
            f"- [{question['category_label']}] {question['question']}" for question in questions
        )
        or "No questions generated.",
    }


