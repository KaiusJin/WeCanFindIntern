"""Shared SQLite serialization, parsing, and FTS5 query helpers."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

_FTS5_QUOTED_OR_TOKEN_RE = re.compile(r'"([^"]+)"|(\S+)')
_FTS5_CLEAN_TOKEN_RE = re.compile(r"[0-9a-zA-Z+#.]+")


def new_uuid() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(UTC)


def format_dt(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        parsed = parse_dt(value)
        if parsed is None:
            return value
        value = parsed
    value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def utc_now_iso() -> str:
    return format_dt(datetime.now(UTC)) or ""


def parse_dt(value: datetime | str | None) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def format_date(value: date | datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = value.strip()
    return text or None


def parse_date(value: date | datetime | str | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = value.strip()
    if not text:
        return None
    return date.fromisoformat(text[:10])


def parse_uuid(value: UUID | str | None) -> UUID | None:
    if value is None or isinstance(value, UUID):
        return value
    text = str(value).strip()
    return UUID(text) if text else None


def dumps_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def loads_json(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return default
        return json.loads(text)
    return value


def in_clause(values: Sequence[Any]) -> tuple[str, list[Any]]:
    params = list(values)
    placeholders = ",".join("?" for _ in params)
    return f"({placeholders})", params


def build_fts5_query(raw_query: str, *, default_operator: str = "AND") -> str:
    """Translate free-text search into safe FTS5 MATCH syntax.

    Preserves quoted phrases, ``OR`` operators, and tech tokens such as ``C++``,
    ``C#``, ``.NET``, and ``Node.js`` while escaping syntax-breaking punctuation
    (e.g. ``-``, ``:``, ``(``, ``)``, ``*``).
    """

    tokens: list[str] = []
    for match in _FTS5_QUOTED_OR_TOKEN_RE.finditer(raw_query or ""):
        phrase, word = match.group(1), match.group(2)
        if phrase is not None:
            parts = _FTS5_CLEAN_TOKEN_RE.findall(phrase)
            if parts:
                tokens.append('"' + " ".join(parts) + '"')
            continue
        if word is None:
            continue
        upper = word.upper()
        if upper == "OR":
            if tokens and tokens[-1] != "OR":
                tokens.append("OR")
            continue
        if upper == "AND":
            continue
        parts = _FTS5_CLEAN_TOKEN_RE.findall(word)
        for part in parts:
            tokens.append(f'"{part}"')

    while tokens and tokens[-1] == "OR":
        tokens.pop()
    if not tokens:
        return ""

    joiner = f" {default_operator} "
    output: list[str] = []
    for token in tokens:
        if token == "OR":
            output.append("OR")
        else:
            if output and output[-1] != "OR":
                output.append(joiner.strip())
            output.append(token)
    return " ".join(output)
