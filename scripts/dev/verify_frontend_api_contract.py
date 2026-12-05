#!/usr/bin/env python3
"""Verify every frontend API reference exists in the OpenAPI route table.

This guards the exact failure class that broke the app before: a frontend
calling endpoints that no longer exist (or vice versa).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from wecanfindintern.api.app import app

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = ROOT / "frontend" / "src"


def _frontend_refs() -> list[str]:
    """Return normalized /api/... references found in the web app."""

    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(FRONTEND_DIR.rglob("*.ts"))
        if not path.name.endswith(".test.ts")
    )
    return [match.group(2) for match in re.finditer(r"([\"'`])(/api/.*?)\1", source)]


def _normalize(path: str) -> str:
    path = path.split("?", 1)[0]
    return re.sub(r"\$\{[^}]+\}", "*", path)


def main() -> int:
    openapi_paths = list(app.openapi()["paths"])
    failures: list[str] = []
    refs = _frontend_refs()
    if not refs:
        print("No frontend API references found; check the source path.")
        return 1

    for ref in sorted(set(refs)):
        normalized = _normalize(ref)
        segments = [
            "[^/]+" if segment == "*" else re.escape(segment)
            for segment in normalized.split("/")
        ]
        expected = re.compile("^" + "/".join(segments) + "$")
        if not any(expected.match(path) for path in openapi_paths):
            failures.append(ref)

    if failures:
        print("Frontend API references missing from the API:")
        for failure in failures:
            print(f"  - {failure}")
        return 1

    print(f"OK: {len(refs)} frontend API references match the OpenAPI route table")
    return 0


if __name__ == "__main__":
    sys.exit(main())
