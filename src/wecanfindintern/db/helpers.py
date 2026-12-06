"""Shared SQLite serialization, parsing, and FTS5 query helpers."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from rapidfuzz import fuzz
from rapidfuzz import process as rf_process
from rapidfuzz.distance import Levenshtein

_FTS5_QUOTED_OR_TOKEN_RE = re.compile(r'"([^"]+)"|(\S+)')
_FTS5_CLEAN_TOKEN_RE = re.compile(r"[0-9a-zA-Z+#.]+")
_PLAIN_ALNUM_RE = re.compile(r"^[0-9a-zA-Z]+$")
_VOCAB_CACHE_LOCK = threading.Lock()
_VOCAB_CACHE: dict[tuple[str, str], tuple[float, list[str]]] = {}
_VOCAB_CACHE_TTL_SECONDS = 120.0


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


def paginate_semantic_rows(
    rows: Sequence[Any],
    *,
    cursor: str | None,
    limit: int,
) -> tuple[list[Any], int, str | None, bool]:
    """Slice pre-sorted semantic result rows using a shared ``sem:<offset>`` cursor."""

    offset = 0
    if cursor:
        if not cursor.startswith("sem:"):
            raise ValueError("Invalid semantic pagination cursor")
        try:
            offset = max(0, int(cursor[4:]))
        except ValueError as exc:
            raise ValueError("Invalid semantic pagination cursor") from exc
    total_count = len(rows)
    page_rows = list(rows[offset : offset + limit])
    next_offset = offset + len(page_rows)
    has_more = next_offset < total_count
    return page_rows, total_count, (f"sem:{next_offset}" if has_more else None), has_more


def in_clause(values: Sequence[Any]) -> tuple[str, list[Any]]:
    params = list(values)
    placeholders = ",".join("?" for _ in params)
    return f"({placeholders})", params


def _format_fts5_term(part: str, *, prefix: bool) -> str:
    if prefix and len(part) >= 3 and _PLAIN_ALNUM_RE.match(part) and not part.isdigit():
        return f'"{part}"*'
    return f'"{part}"'


def build_fts5_query(
    raw_query: str,
    *,
    default_operator: str = "AND",
    prefix: bool = True,
) -> str:
    """Translate free-text search into safe FTS5 MATCH syntax.

    Preserves quoted phrases, ``OR`` operators, and tech tokens such as ``C++``,
    ``C#``, ``.NET``, and ``Node.js`` while escaping syntax-breaking punctuation
    (e.g. ``-``, ``:``, ``(``, ``)``, ``*``). Plain alphanumeric tokens of length
    >= 3 receive prefix matching (``"dev"*``) unless ``prefix=False``.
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
            tokens.append(_format_fts5_term(part, prefix=prefix))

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


def _load_fts5_vocab(conn: sqlite3.Connection, vocab_table: str) -> list[str]:
    db_list = conn.execute("PRAGMA database_list;").fetchall()
    first_db = db_list[0] if db_list else None
    db_file = (
        str(first_db["file"] if isinstance(first_db, dict) else first_db[2])
        if first_db is not None
        else ""
    )
    cache_key = (db_file, vocab_table)
    now = time.monotonic()
    with _VOCAB_CACHE_LOCK:
        cached = _VOCAB_CACHE.get(cache_key)
        if cached and (now - cached[0]) < _VOCAB_CACHE_TTL_SECONDS:
            return cached[1]
    try:
        rows = conn.execute(
            f"SELECT term FROM {vocab_table} WHERE length(term) >= 3;"
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    terms = [str(row["term"] if isinstance(row, dict) else row[0]) for row in rows]
    if db_file:
        with _VOCAB_CACHE_LOCK:
            _VOCAB_CACHE[cache_key] = (now, terms)
    return terms


def build_fuzzy_fts5_query(
    conn: sqlite3.Connection,
    vocab_table: str,
    raw_query: str,
    *,
    default_operator: str = "AND",
) -> str:
    """Expand misspelled tokens against an FTS5 vocabulary table using rapidfuzz."""

    vocab = _load_fts5_vocab(conn, vocab_table)
    if not vocab:
        return ""

    groups: list[str] = []
    expanded_any = False
    for match in _FTS5_QUOTED_OR_TOKEN_RE.finditer(raw_query or ""):
        phrase, word = match.group(1), match.group(2)
        if phrase is not None:
            parts = _FTS5_CLEAN_TOKEN_RE.findall(phrase)
            if parts:
                groups.append('"' + " ".join(parts) + '"')
            continue
        if word is None:
            continue
        upper = word.upper()
        if upper == "OR":
            if groups and groups[-1] != "OR":
                groups.append("OR")
            continue
        if upper == "AND":
            continue
        for part in _FTS5_CLEAN_TOKEN_RE.findall(word):
            lowered = part.lower()
            base_expr = _format_fts5_term(part, prefix=True)
            if len(lowered) < 4 or lowered.isdigit() or not _PLAIN_ALNUM_RE.match(lowered):
                groups.append(base_expr)
                continue
            max_dist = 1 if len(lowered) <= 5 else 2
            candidates = rf_process.extract(
                lowered,
                vocab,
                scorer=fuzz.ratio,
                score_cutoff=65.0,
                limit=8,
            )
            close_terms: list[str] = []
            for term, _score, _idx in candidates:
                if term == lowered:
                    continue
                if Levenshtein.distance(lowered, term) <= max_dist:
                    close_terms.append(term)
                if len(close_terms) >= 3:
                    break
            if close_terms:
                expanded_any = True
                alts = [base_expr, *(f'"{term}"' for term in close_terms)]
                groups.append("(" + " OR ".join(alts) + ")")
            else:
                groups.append(base_expr)

    if not expanded_any:
        return ""
    while groups and groups[-1] == "OR":
        groups.pop()
    if not groups:
        return ""

    joiner = default_operator.strip()
    output: list[str] = []
    for item in groups:
        if item == "OR":
            output.append("OR")
        else:
            if output and output[-1] != "OR":
                output.append(joiner)
            output.append(item)
    return " ".join(output)
