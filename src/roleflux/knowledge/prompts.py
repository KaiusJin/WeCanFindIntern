"""LLM prompts for Knowledge Wiki extraction and page drafting."""

from __future__ import annotations

import json
from typing import Any


def extract_claims_system_prompt() -> str:
    return (
        "You extract structured factual claims about a job-seeking student/candidate.\n"
        "Rules:\n"
        "- Only extract facts directly stated in the input. Never invent metrics, dates, or URLs.\n"
        "- Each claim must have a kind in: identity, education, experience, project, skill, "
        "achievement, interest, goal, constraint, work_style.\n"
        "- Use stable subject_key prefixes like 'skill:python', 'experience:shopify-intern', "
        "'project:campus-map', 'goal:summer-2027'.\n"
        "- For skill claims, include attributes.level (0=aware, 1=used, 2=proficient, 3=advanced, "
        "4=expert) and attributes.display.\n"
        "- Keep statements concise (1 sentence) and include a short verbatim evidence quote."
    )


def extract_claims_user_prompt(
    source_label: str, text: str, known: list[dict[str, str]] | None = None
) -> str:
    prompt = f"Source: {source_label}\n\nContent:\n{text[:12000]}"
    if known:
        prompt += (
            "\n\nAlready known facts (JSON). Do not extract a fact again if it says the same"
            " thing in other words. When the content changes a known fact, reuse its"
            " subject_key.\n" + json.dumps(known, ensure_ascii=False)[:6000]
        )
    return prompt


def known_claims_for_prompt(claims: list[Any], limit: int = 80) -> list[dict[str, str]]:
    return [
        {"kind": c.kind, "subject_key": c.subject_key, "statement": c.statement}
        for c in claims[:limit]
    ]


def draft_page_system_prompt() -> str:
    return (
        "You draft one clean Markdown page for the candidate's personal Knowledge Wiki.\n"
        "Rules:\n"
        "- Use ONLY the provided claims. Do not invent facts, links, or numbers.\n"
        "- Cite supporting claim IDs inline as `[claim:<id>]` at the end of bullets/paragraphs.\n"
        "- List every cited claim ID in `claim_ids`.\n"
        "- Keep the Markdown crisp, scannable, and well-structured."
    )


def draft_page_user_prompt(
    slug: str, title: str, claims: list[dict[str, Any]], language: str
) -> str:
    lang_note = "Write in Chinese (简体中文)." if language == "zh" else "Write in English."
    return (
        f"Page slug: {slug}\nTitle: {title}\n{lang_note}\n\n"
        "Claims (JSON):\n" + json.dumps(claims, ensure_ascii=False)[:14000]
    )
