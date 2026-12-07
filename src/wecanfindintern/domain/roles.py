"""Role family and seniority from a job title. Pure rules, no I/O."""

from __future__ import annotations

import re

from wecanfindintern.domain.classification import normalize_for_matching

ROLE_FAMILIES: tuple[str, ...] = (
    "backend",
    "frontend",
    "fullstack",
    "mobile",
    "data",
    "ml",
    "infra",
    "security",
    "qa",
    "embedded",
    "hardware",
    "research",
    "product",
    "design",
    "software",
    "other",
)

# Checked in order; the first family with a matching phrase wins.
_FAMILY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "ml",
        (
            "machine learning",
            "ml engineer",
            "ml ",
            "ai engineer",
            "deep learning",
            "computer vision",
            "nlp",
            "llm",
            "applied scientist",
            "artificial intelligence",
        ),
    ),
    (
        "data",
        (
            "data scien",
            "data analy",
            "data engineer",
            "analytics",
            "business intelligence",
            "bi developer",
            "quantitative",
            "quant ",
        ),
    ),
    ("security", ("security", "cyber", "penetration", "infosec")),
    (
        "infra",
        (
            "devops",
            "site reliability",
            "sre",
            "platform engineer",
            "cloud engineer",
            "infrastructure",
            "systems administrator",
            "network engineer",
        ),
    ),
    ("mobile", ("ios", "android", "mobile", "flutter", "react native")),
    ("fullstack", ("full stack", "full-stack", "fullstack")),
    (
        "frontend",
        ("front end", "front-end", "frontend", "ui engineer", "web developer", "ui developer"),
    ),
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
_SENIOR = re.compile(r"\b(?:senior|sr|staff|principal|lead|manager|director|architect|head)\b")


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


# Words that find a family's postings in full-text search (FTS5 phrases, OR-joined).
ROLE_SEARCH_TERMS: dict[str, tuple[str, ...]] = {
    "backend": ("backend", "back end", "server", "api"),
    "frontend": ("frontend", "front end", "web developer", "ui developer", "react"),
    "fullstack": ("full stack", "fullstack"),
    "mobile": ("mobile", "ios", "android"),
    "data": ("data scientist", "data science", "data analyst", "data engineer", "analytics"),
    "ml": ("machine learning", "ml", "ai", "deep learning", "computer vision", "nlp"),
    "infra": ("devops", "site reliability", "infrastructure", "platform engineer", "cloud"),
    "security": ("security", "cyber"),
    "qa": ("qa", "quality assurance", "test engineer", "sdet"),
    "embedded": ("embedded", "firmware", "fpga", "robotics"),
    "hardware": ("hardware", "electrical engineer", "asic", "pcb"),
    "research": ("research", "scientist"),
    "product": ("product manager", "program manager", "business analyst"),
    "design": ("designer", "ux", "user experience"),
    "software": ("software", "developer", "programmer"),
}


def resolve_role_family(text: str | None) -> str:
    """A family name as given, or the family of free text like 'data scientist'."""

    value = (text or "").strip().lower()
    if value in ROLE_FAMILIES:
        return value
    return role_family(value)


def role_search_query(families: list[str] | tuple[str, ...]) -> str:
    """FTS query matching any of the families' typical title words."""

    phrases: list[str] = []
    for family in families:
        for phrase in ROLE_SEARCH_TERMS.get(resolve_role_family(family), ()):
            quoted = f'"{phrase}"'
            if quoted not in phrases:
                phrases.append(quoted)
    return " OR ".join(phrases)
