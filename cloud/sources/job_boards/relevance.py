"""Title filtering for ATS postings. Location scope lives in ``domain.location``."""

from __future__ import annotations

import re

# Strong signals mark a CS role even next to a business word.
CS_TITLE = re.compile(
    r"software|\bswe\b|\bsde\b|develop(?:er|ment engineer)|programmer|back[- ]?end|front[- ]?end|"
    r"full[- ]?stack|\bweb\b|mobile|\bios\b|android|devops|\bsre\b|site reliability|platform|"
    r"infrastructure|cloud|\bdata\b|analytics|machine learning|\bml\b|mlops|\bai\b|"
    r"artificial intelligence|deep learning|computer|computational|\bnlp\b|\bllm|"
    r"research engineer|applied scien|security|cyber|\bqa\b|quality assurance|test automation|"
    r"\bsdet\b|embedded|firmware|systems? (?:software|engineer)|quant\w*|trading|trader|"
    r"algorithm|compiler|robot\w*|autonom\w*|perception|reinforcement|neural|"
    r"forward deployed|solutions engineer|business intelligence|\bgis\b|automation|"
    r"information (?:technology|systems)|\bit\b",
    re.I,
)
# Weak signals count unless a non-CS keyword is present.
WEAK_CS_TITLE = re.compile(
    r"research\w*|scientist|science|technolog\w*|analyst|applied|model\w*|simulation|digital|"
    r"\bphd\b",
    re.I,
)
NON_CS_TITLE = re.compile(
    r"mechanical|civil|chemical|structural|electrical|hardware|\bfpga\b|\basic\b|analog|"
    r"\brf\b|marketing|\bsales\b|product manag|product design|\bux\b|supply chain|"
    r"manufacturing|finance|financial|policy|\btax\b|biolog|clinical|chemist|materials|"
    r"process engineer|industrial|environmental|nuclear|aerospace engineer|thermal|cryogenic|"
    r"spacecraft|propulsion|avionics|economics|consulting|investment|project manag|"
    r"\bbusiness analyst",
    re.I,
)
ALWAYS_REJECT_TITLE = re.compile(
    r"recruit|accounting|\blegal\b|\bmba\b|graphic design|investment banking|human resources|"
    r"\bhr\b|paralegal|nurs(?:e|ing)",
    re.I,
)
INTERN_TITLE = re.compile(
    r"\b(?:intern|interns|internship|co-?op|coop|student|studentship|apprentice\w*|fellows?|"
    r"fellowship|placement|resident|residency|trainee|summer analyst)\b",
    re.I,
)


def title_kind(title: str, *, intern_hint: bool = False) -> str | None:
    """Return 'internship' for in-scope CS internship titles, else None."""
    if ALWAYS_REJECT_TITLE.search(title):
        return None
    strong = bool(CS_TITLE.search(title))
    weak = bool(WEAK_CS_TITLE.search(title)) and not NON_CS_TITLE.search(title)
    if not (strong or weak):
        return None
    if intern_hint or INTERN_TITLE.search(title):
        return "internship"
    return None

