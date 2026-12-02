"""Title filtering and thin location delegation for ATS postings."""

from __future__ import annotations

import re
from collections.abc import Iterable

from wecanfindintern.domain.location import (
    COUNTRY_NAMES,
    Location,
    format_location_display,
    parse_location,
)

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

_SPLIT = re.compile(r"[;|/\n]| or | and |·")
_REMOTE_STRIP = re.compile(r"\b(?:remote|worldwide|work from home|wfh|anywhere)\b", re.I)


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


def _chunks(text: str | None) -> list[str]:
    return [c.strip() for c in _SPLIT.split(text or "") if c.strip()]


def countries_in(text: str | None) -> set[str]:
    """Extract recognized country codes from a multi-location string."""
    found: set[str] = set()
    for chunk in _chunks(text):
        loc = parse_location(chunk)
        code = loc.country_code
        if code is None and loc.normalized == "remote":
            remainder = _REMOTE_STRIP.sub("", chunk).strip(" ,-:/()")
            if remainder:
                code = parse_location(remainder).country_code
        if code in COUNTRY_NAMES:
            found.add(code)
    return found


def pick_parsed_location(candidates: Iterable[str | None], countries: set[str]) -> Location:
    """Pick and parse one in-scope Location via domain.location."""
    chunks = [chunk for text in candidates for chunk in _chunks(text)]
    for chunk in chunks:
        loc = parse_location(chunk)
        if loc.normalized == "remote":
            return loc
        if loc.country_code in countries:
            return loc
    known = next(iter(countries)) if len(countries) == 1 else None
    if known:
        for chunk in chunks:
            loc = parse_location(chunk, known_country=known)
            if loc.country_code in countries:
                return loc
        return (
            parse_location(chunks[0], known_country=known)
            if chunks
            else parse_location(COUNTRY_NAMES[known])
        )
    return parse_location(chunks[0]) if chunks else Location()


def pick_location(candidates: Iterable[str | None], countries: set[str]) -> str | None:
    """Pick and normalize one in-scope display location via domain.location."""
    return format_location_display(pick_parsed_location(candidates, countries))
