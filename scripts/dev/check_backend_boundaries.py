#!/usr/bin/env python3
"""Enforce backend DDD and vertical-slice import boundaries via AST inspection."""

from __future__ import annotations

import ast
import sys
from collections import defaultdict
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "wecanfindintern"

BOUNDED_CONTEXTS = frozenset(
    {
        "agent",
        "ats",
        "catalog",
        "cover_letter",
        "feedback",
        "growth",
        "interview",
        "knowledge",
        "profile",
        "recommendations",
        "tracker",
        "waterlooworks",
    }
)

INFRASTRUCTURE_PACKAGES = frozenset({"db", "llm", "platform"})

FORBIDDEN_DOMAIN_IMPORTS = frozenset(
    {
        "fastapi",
        "starlette",
        "sqlite3",
        "httpx",
        "uvicorn",
        "openai",
        "psycopg",
    }
)


def _iter_imports(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.append((node.lineno, node.module))
    return found


def check_boundaries(root: Path = SRC_ROOT) -> list[str]:
    violations: list[str] = []
    pkg_edges: dict[str, set[str]] = defaultdict(set)
    py_files = sorted(root.rglob("*.py"))

    for path in py_files:
        rel = path.relative_to(root)
        parts = rel.parts
        if "tests" in parts or "__pycache__" in parts:
            continue

        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            violations.append(f"{rel}: syntax error ({exc})")
            continue

        context = parts[0] if parts and parts[0] in BOUNDED_CONTEXTS else None
        is_infra = bool(parts and parts[0] in INFRASTRUCTURE_PACKAGES)
        is_domain = "domain" in parts[:-1]
        feature_slice = (
            parts[2]
            if context and len(parts) >= 4 and parts[1] == "features"
            else None
        )

        for lineno, module in _iter_imports(tree):
            top = module.split(".")[0]

            # Rule 1: Domain modules must remain pure (no HTTP/DB/framework I/O).
            if is_domain and top in FORBIDDEN_DOMAIN_IMPORTS:
                violations.append(
                    f"{rel}:{lineno}: domain module imports forbidden I/O/framework '{module}'"
                )

            if not module.startswith("wecanfindintern."):
                continue
            mod_parts = module.split(".")[1:]
            if not mod_parts:
                continue
            src_pkg = parts[0] if len(parts) > 1 else parts[0].removesuffix(".py")
            dst_pkg = mod_parts[0]
            if dst_pkg != src_pkg:
                pkg_edges[src_pkg].add(dst_pkg)
            target_ctx = mod_parts[0] if mod_parts[0] in BOUNDED_CONTEXTS else None

            # Rule 2: Infrastructure packages must never import bounded contexts.
            if is_infra and target_ctx:
                violations.append(
                    f"{rel}:{lineno}: infrastructure '{parts[0]}' imports "
                    f"bounded context '{target_ctx}' ('{module}')"
                )

            # Rule 3: Bounded contexts must never import the outer api composition root.
            if context and mod_parts[0] == "api":
                violations.append(
                    f"{rel}:{lineno}: context '{context}' imports "
                    f"outer composition root '{module}'"
                )

            # Rule 4: Contexts must never import another context's infrastructure layer.
            if (
                context
                and target_ctx
                and target_ctx != context
                and len(mod_parts) >= 2
                and mod_parts[1] == "infrastructure"
            ):
                violations.append(
                    f"{rel}:{lineno}: context '{context}' imports "
                    f"'{target_ctx}.infrastructure' directly ('{module}')"
                )

            # Rule 5: Sibling feature slices within a context must not import each other.
            if (
                feature_slice
                and target_ctx == context
                and len(mod_parts) >= 3
                and mod_parts[1] == "features"
                and mod_parts[2] not in {feature_slice, "dependencies"}
            ):
                violations.append(
                    f"{rel}:{lineno}: feature slice '{context}/features/{feature_slice}' "
                    f"imports sibling slice '{mod_parts[2]}' ('{module}')"
                )

    # Rule 6: Top-level package dependency graph must be completely acyclic.
    found_cycles: set[tuple[str, ...]] = set()
    for start in sorted(pkg_edges):
        stack: list[tuple[str, list[str]]] = [(start, [start])]
        while stack:
            node, path = stack.pop()
            for nxt in pkg_edges.get(node, ()):
                if nxt == start and len(path) >= 2:
                    min_node = min(path)
                    idx = path.index(min_node)
                    found_cycles.add(tuple(path[idx:] + path[:idx]))
                elif nxt not in path and len(path) < 6:
                    stack.append((nxt, [*path, nxt]))
    for cycle in sorted(found_cycles):
        violations.append(
            "package dependency cycle detected: " + " -> ".join([*cycle, cycle[0]])
        )

    return violations


def main() -> int:
    violations = check_boundaries()
    if violations:
        print("Backend architecture boundary violations detected:", file=sys.stderr)
        for item in violations:
            print(f"  - {item}", file=sys.stderr)
        return 1
    py_count = sum(
        1 for p in SRC_ROOT.rglob("*.py") if "tests" not in p.parts and "__pycache__" not in p.parts
    )
    print(f"OK: {py_count} backend modules respect DDD and vertical-slice boundaries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
