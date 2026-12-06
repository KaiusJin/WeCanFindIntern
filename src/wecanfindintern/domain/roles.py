"""Role family and seniority from a job title. Pure rules, no I/O."""

from __future__ import annotations

import re

from wecanfindintern.domain.classification import normalize_for_matching

ROLE_FAMILIES: tuple[str, ...] = (
    "backend", "frontend", "fullstack", "mobile", "data", "ml", "infra", "security",
    "qa", "embedded", "hardware", "research", "product", "design", "software", "other",
)

# Checked in order; the first family with a matching phrase wins.
_FAMILY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ml", ("machine learning", "ml engineer", "ml ", "ai engineer", "deep learning",
            "computer vision", "nlp", "llm", "applied scientist", "artificial intelligence")),
    ("data", ("data scien", "data analy", "data engineer", "analytics", "business intelligence",
              "bi developer", "quantitative", "quant ")),
    ("security", ("security", "cyber", "penetration", "infosec")),
    ("infra", ("devops", "site reliability", "sre", "platform engineer", "cloud engineer",
               "infrastructure", "systems administrator", "network engineer")),
    ("mobile", ("ios", "android", "mobile", "flutter", "react native")),
    ("fullstack", ("full stack", "full-stack", "fullstack")),
    ("frontend", ("front end", "front-end", "frontend", "ui engineer", "web developer",
                  "ui developer")),
    ("backend", ("back end", "back-end", "backend", "server", "api engineer")),
    ("qa", ("qa ", "quality assurance", "test engineer", "sdet", "test automation", "tester")),
    ("embedded", ("embedded", "firmware", "fpga", "robotics")),
    ("hardware", ("hardware", "electrical engineer", "asic", "pcb", "circuit")),
    ("research", ("research", "scientist")),
    ("product", ("product manager", "product owner", "program manager", "business analyst")),
    ("design", ("designer", "ux", "user experience")),
    ("software", ("software", "developer", "engineer", "programmer")),
)

SENIORITIES: tuple[str, ...] = ("intern", "new_grad", "junior", "mid", "senior")

_INTERN = re.compile(r"\b(?:intern(?:ship)?|co[ -]?op|student|placement|summer analyst)\b")
_NEW_GRAD = re.compile(r"\b(?:new grad(?:uate)?|graduate|early career|university grad)\b")
_JUNIOR = re.compile(r"\b(?:junior|jr|entry[ -]level|associate)\b")
_SENIOR = re.compile(
    r"\b(?:senior|sr|staff|principal|lead|manager|director|architect|head)\b"
)


def role_family(title: str | None) -> str:
    text = f" {normalize_for_matching(title)} "
    for family, phrases in _FAMILY_RULES:
        if any(phrase in text for phrase in phrases):
            return family
    return "other"


def seniority(title: str | None, opportunity_type: str | None = None) -> str:
    text = normalize_for_matching(title)
    kind = (opportunity_type or "").strip().lower()
    if kind in {"internship", "co_op", "apprenticeship"} or _INTERN.search(text):
        return "intern"
    if kind == "new_grad" or _NEW_GRAD.search(text):
        return "new_grad"
    if _SENIOR.search(text):
        return "senior"
    if _JUNIOR.search(text):
        return "junior"
    return "mid"
