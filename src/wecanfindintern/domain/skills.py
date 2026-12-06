"""Canonical skill keys shared by the Wiki, gap analysis, and recommendation scoring.

A skill key is the lowercase matching form of the canonical name, so "JS",
"javascript" and "JavaScript" all become ``javascript``. Aliases are kept in
groups; the first entry of a group is canonical.
"""

from __future__ import annotations

from collections.abc import Iterable

from wecanfindintern.domain.classification import normalize_for_matching

ALIAS_GROUPS: tuple[tuple[str, ...], ...] = (
    ("javascript", "js", "ecmascript"),
    ("typescript", "ts"),
    ("python", "py", "python3"),
    ("machine learning", "ml"),
    ("natural language processing", "nlp"),
    ("artificial intelligence", "ai"),
    ("large language models", "llm", "llms"),
    ("go", "golang"),
    ("react", "react.js", "reactjs"),
    ("node.js", "node", "nodejs"),
    ("postgresql", "postgres", "psql"),
    ("kubernetes", "k8s"),
    ("amazon web services", "aws"),
    ("google cloud platform", "gcp", "google cloud"),
    ("microsoft azure", "azure"),
    ("c++", "cpp"),
    ("c#", "csharp"),
    ("ci/cd", "ci cd", "continuous integration"),
    ("rest api", "rest", "restful api", "restful"),
    ("sql", "structured query language"),
    ("next.js", "nextjs"),
    ("vue", "vue.js", "vuejs"),
    ("tensorflow", "tf"),
    ("pytorch", "torch"),
    ("scikit-learn", "sklearn"),
)

_CANONICAL: dict[str, str] = {}
_GROUP: dict[str, tuple[str, ...]] = {}
for _group in ALIAS_GROUPS:
    _normalized = tuple(normalize_for_matching(name) for name in _group)
    for _name in _normalized:
        _CANONICAL[_name] = _normalized[0]
        _GROUP[_name] = _normalized

# Every name maps to its other spellings; used by keyword matching.
SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    name: tuple(other for other in group if other != name) for name, group in _GROUP.items()
}


def skill_key(value: str | None) -> str:
    """Canonical matching key for one skill name ('' when empty)."""

    normalized = normalize_for_matching((value or "").replace("_", " "))
    return _CANONICAL.get(normalized, normalized)


def skill_keys(values: Iterable[str | None]) -> list[str]:
    """Canonical keys in input order, without blanks or duplicates."""

    seen: dict[str, None] = {}
    for value in values:
        key = skill_key(value)
        if key:
            seen.setdefault(key, None)
    return list(seen)


def spellings(key: str) -> tuple[str, ...]:
    """All matching forms of a canonical key, canonical first."""

    canonical = skill_key(key)
    return _GROUP.get(canonical, (canonical,)) if canonical else ()
