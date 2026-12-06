"""LLM prompts for requirement extraction, gap explanation, and growth plan generation."""

from __future__ import annotations

import json
from typing import Any


def extract_requirements_system_prompt() -> str:
    return (
        "You extract structured skill and qualification requirements from one job description.\n"
        "Rules:\n"
        "- kind must be one of: hard_skill, soft_skill, domain, education, experience_years, "
        "authorization, other.\n"
        "- must=true for required qualifications, must=false for nice-to-have/preferred.\n"
        "- Set level_hint=3 only when the JD explicitly demands deep expertise or 3+ years.\n"
        "- Never invent requirements not present in the JD."
    )


def extract_requirements_user_prompt(title: str, company: str, jd: str) -> str:
    return f"Role: {title} @ {company}\n\nJob Description:\n{jd[:8000]}"


def explain_gaps_system_prompt() -> str:
    return (
        "You write brief, grounded explanations for the candidate's highest-severity skill gaps.\n"
        "For each gap, explain why it matters for the target role and list any transferable "
        "claim IDs from the candidate's Wiki summary. Never invent URLs or facts."
    )


def explain_gaps_user_prompt(gaps: list[dict[str, Any]], wiki_summary: str, language: str) -> str:
    lang = "Write in Chinese (简体中文)." if language == "zh" else "Write in English."
    return (
        f"{lang}\n\nCandidate Wiki Summary:\n{wiki_summary[:3000]}\n\n"
        "Top Gaps:\n" + json.dumps(gaps, ensure_ascii=False)[:6000]
    )


def generate_plan_system_prompt() -> str:
    return (
        "You create a practical week-by-week growth plan to close the candidate's skill gaps.\n"
        "Rules:\n"
        "- Every task must reference relevant skill_keys in `gap_keys`, have a concrete "
        "`deliverable`, and realistic `est_hours`.\n"
        "- Total hours per week MUST NOT exceed hours_per_week * 1.1.\n"
        "- Cover all top-5 severity gaps across the plan.\n"
        "- Do NOT invent URLs; suggest resource categories or search keywords only."
    )


def generate_plan_user_prompt(
    *,
    title_hint: str,
    gaps: list[dict[str, Any]],
    hours_per_week: float,
    weeks: int,
    start_date: str,
    end_date: str,
    focus: str,
    language: str,
    validation_errors: list[str] | None = None,
) -> str:
    lang = "Write in Chinese (简体中文)." if language == "zh" else "Write in English."
    err_block = (
        "\n\nFix these validation errors from the previous draft:\n"
        + "\n".join(f"- {e}" for e in validation_errors)
        if validation_errors
        else ""
    )
    return (
        f"{lang}\nTarget: {title_hint}\n"
        f"Budget: {hours_per_week} hours/week over {weeks} weeks ({start_date} to {end_date}).\n"
        f"Priority focus: {focus or 'top gaps'}\n\n"
        "Gaps:\n" + json.dumps(gaps[:15], ensure_ascii=False)[:6000] + err_block
    )


def replan_system_prompt() -> str:
    return (
        "You adjust the remaining weeks of an active growth plan based on the user's weekly "
        "progress and reflection. Keep total hours per week within hours_per_week * 1.1. "
        "Do NOT invent URLs."
    )


def replan_user_prompt(
    *,
    plan_title: str,
    completed_summary: str,
    reflection: str,
    remaining_weeks: list[int],
    hours_per_week: float,
    start_date: str,
    end_date: str,
    language: str,
) -> str:
    lang = "Write in Chinese (简体中文)." if language == "zh" else "Write in English."
    return (
        f"{lang}\nPlan: {plan_title}\nRemaining weeks: {remaining_weeks}\n"
        f"Budget: {hours_per_week}h/week ({start_date}..{end_date})\n\n"
        f"Progress so far:\n{completed_summary}\n\n"
        f"User reflection:\n{reflection}"
    )
