"""Explicit user preferences: authoritative over inferred memories."""

from __future__ import annotations

PREFERENCE_LONG_TERM_MEMORY = "LONG_TERM_MEMORY"
LONG_TERM_MEMORY_DISABLED = "DISABLED"


def long_term_memory_enabled(preferences: dict[str, str]) -> bool:
    return (
        preferences.get(PREFERENCE_LONG_TERM_MEMORY, "ENABLED")
        != LONG_TERM_MEMORY_DISABLED
    )


def render_preferences_for_prompt(preferences: dict[str, str]) -> str:
    visible = {
        key: value
        for key, value in preferences.items()
        if key != PREFERENCE_LONG_TERM_MEMORY
    }
    if not visible:
        return ""
    lines = [
        "User settings (explicitly configured; follow these over inferred preferences):"
    ]
    lines.extend(
        f"- {key}: {value}" for key, value in sorted(visible.items())
    )
    return "\n".join(lines)
