"""Cleaning raw location text before it is looked up.

Job boards wrap the place in words that are not places: work-mode labels
("Hybrid - Toronto, ON", "Chicago (On-site)"), postal codes and LinkedIn's
"... Metropolitan Area". Some fields also list several places at once.

A place is Remote when the text says remote and does not say hybrid: a hybrid
job is done at its place ("Hybrid (Remote 2 days/week), Toronto, ON").
"""

from __future__ import annotations

import re

_REMOTE_WORDS = r"(?:remote|work from home|wfh|anywhere|worldwide|telecommut\w*)"
_REMOTE = re.compile(rf"\b{_REMOTE_WORDS}\b", re.IGNORECASE)
_HYBRID = re.compile(r"\bhybrid\b", re.IGNORECASE)

_MODE = r"(?:hybrid|on[- ]?site|in[- ]?office|in[- ]?person|office[- ]based)"
# A bracketed work-mode note anywhere: "(Remote 2 days/week)", "(On-site)".
_MODE_NOTE = re.compile(rf"\([^)]*\b(?:{_MODE}|{_REMOTE_WORDS})\b[^)]*\)", re.IGNORECASE)
_BRACKETED = re.compile(r"\([^)]*\)")
_LEADING_MODE = re.compile(rf"^\s*{_MODE}\b\s*(?:[-–—:|]\s*|in\s+)?", re.IGNORECASE)
_TRAILING_MODE = re.compile(rf"\s*[-–—:|]\s*{_MODE}\s*$", re.IGNORECASE)
_POSTAL_CODE = re.compile(
    r"\b(?:\d{5}(?:-\d{4})?|[A-Z]\d[A-Z]\s?\d[A-Z]\d)\b",
    re.IGNORECASE,
)
# "Greater Seattle Area", "Greater Toronto", "Metro Vancouver", "NYC Metro".
_METRO = re.compile(
    r"^(?:(?:greater|metro)\s+(?P<after>.+?)(?:\s+(?:metropolitan\s+|metro\s+)?area)?"
    r"|(?P<before>.+?)\s+(?:(?:metropolitan\s+|metro\s+)?area|metro))$",
    re.IGNORECASE,
)

# Separators between different places. " and " is one too, except inside
# "Newfoundland and Labrador".
_PLACE_SEPARATOR = re.compile(
    r"\s*(?:[;|\n·•]|\s/\s|/|\s+or\s+|(?<!newfoundland)\s+and\s+)\s*",
    re.IGNORECASE,
)
# Inside one place: commas, spaced dashes and brackets separate its parts.
_PART_SEPARATOR = re.compile(r"\s*(?:,|\s[-–—]\s|[()])\s*")
# Placeholders boards put where a place should be.
_NOT_A_PLACE = re.compile(
    r"\b(?:n/a|not specified|multiple locations|various locations|tbd)\b",
    re.IGNORECASE,
)
# "US-CA-San Jose": country and region codes glued on with hyphens.
_CODE_PREFIX = re.compile(r"^[A-Za-z]{2,3}-[A-Za-z]{2}-")


def is_remote(text: str | None) -> bool:
    """Remote, and not hybrid."""
    return bool(text and _REMOTE.search(text) and not _HYBRID.search(text))


def split_places(text: str | None) -> list[str]:
    """``"New York, NY; Toronto, ON"`` -> ``["New York, NY", "Toronto, ON"]``.

    Separators inside brackets do not count: "(Remote 2 days/week)" is a note.
    """
    value = _NOT_A_PLACE.sub("", text or "")
    notes: list[str] = []

    def hide(match: re.Match[str]) -> str:
        notes.append(match.group(0))
        return f"\x00{len(notes) - 1}\x00"

    hidden = _BRACKETED.sub(hide, value)
    places = [part.strip() for part in _PLACE_SEPARATOR.split(hidden) if part.strip()]
    return [re.sub(r"\x00(\d+)\x00", lambda m: notes[int(m[1])], place) for place in places]


def clean(text: str) -> str:
    """Drop work-mode labels and postal codes; keep the place."""
    value = _NOT_A_PLACE.sub("", text.strip())
    value = _MODE_NOTE.sub("", value)
    # Only hybrid text reaches here with remote words in it; they are noise.
    value = _REMOTE.sub("", value).strip(" ,-–—:|")
    value = _LEADING_MODE.sub("", value)
    value = _TRAILING_MODE.sub("", value)
    return _POSTAL_CODE.sub("", value).strip(" ,-–—:")


def parts(text: str) -> list[str]:
    """Split one place into its parts, most specific first as written."""
    if "," not in text and _CODE_PREFIX.match(text):
        return [part.strip() for part in text.split("-", 2) if part.strip()]
    return [part for part in (p.strip(" .") for p in _PART_SEPARATOR.split(text)) if part]


def metro_core(part: str) -> str | None:
    """``"Greater Seattle Area"`` -> ``"Seattle"``; None when not a metro phrase."""
    match = _METRO.match(part)
    return (match["after"] or match["before"]) if match else None
