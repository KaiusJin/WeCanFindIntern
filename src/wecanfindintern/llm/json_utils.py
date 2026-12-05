"""JSON cleaning, balanced fallback parsing, and incremental array extraction for LLM outputs."""

from __future__ import annotations

import json
import re
from typing import Any

from wecanfindintern.llm.providers import JSON_RESPONSE_PROVIDERS


def clean_json_text(text: str) -> str:
    """Extract the JSON block from an LLM response and strip fences."""

    if not text:
        return ""
    cleaned = re.sub(r"^```(?:json)?", "", text.strip(), flags=re.MULTILINE)
    cleaned = re.sub(r"```$", "", cleaned.strip(), flags=re.MULTILINE).strip()
    match = re.search(r"(\{.*\}|\[.*\])", cleaned, re.DOTALL)
    if match:
        return match.group(1).strip()
    return cleaned


def parse_json(text: str) -> Any:
    """Parse an LLM response as JSON, tolerating markdown fences and prose."""

    try:
        parsed = json.loads(clean_json_text(text))
    except json.JSONDecodeError as error:
        parsed = _find_last_json(clean_json_text(text))
        if parsed is None:
            raise ValueError(f"invalid JSON response: {error}") from error
    if not isinstance(parsed, (dict, list)):
        raise ValueError("LLM response was not a JSON object or array.")
    return parsed


def _find_last_json(text: str) -> Any:
    """Locate the last balanced JSON value when models emit extra blocks.

    Some providers return a reasoning/scratch block followed by the real JSON
    answer. ``json.loads`` rejects those concatenated documents, so fall back
    to scanning for the last balanced JSON value in the text.
    """

    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.rfind(opener)
        while start != -1:
            depth = 0
            in_string = False
            escaped = False
            for index in range(start, len(text)):
                char = text[index]
                if in_string:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == '"':
                        in_string = False
                    continue
                if char == '"':
                    in_string = True
                elif char == opener:
                    depth += 1
                elif char == closer:
                    depth -= 1
                    if depth == 0:
                        candidate = text[start : index + 1]
                        try:
                            parsed = json.loads(candidate)
                        except json.JSONDecodeError:
                            break
                        if isinstance(parsed, (dict, list)):
                            return parsed
            start = text.rfind(opener, 0, start)
    return None


def json_response_format(provider: str) -> dict[str, str] | None:
    """``json_object`` mode for providers that support it; ``None`` otherwise."""

    if provider in JSON_RESPONSE_PROVIDERS:
        return {"type": "json_object"}
    return None


def extract_json_array_objects(buffer: str) -> tuple[list[Any], str]:
    """Pop complete top-level objects from a partially streamed JSON array.

    Returns the finished objects and the remainder to keep buffering. Used
    by streaming endpoints so each array element can be emitted the moment
    its closing brace arrives.
    """

    start = buffer.find("[")
    if start == -1:
        return [], buffer
    body = buffer[start + 1 :]
    objects: list[Any] = []
    consumed = 0
    index = 0
    depth = 0
    in_string = False
    escaped = False
    object_start: int | None = None
    while index < len(body):
        char = body[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == "{":
            if depth == 0:
                object_start = index
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0 and object_start is not None:
                try:
                    objects.append(json.loads(body[object_start : index + 1]))
                    consumed = index + 1
                except json.JSONDecodeError:
                    pass
                object_start = None
        index += 1
    return objects, "[" + body[consumed:]
