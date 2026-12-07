"""Deterministic reply formatters (no model round trip)."""

from __future__ import annotations

from typing import Any

from wecanfindintern.agent.presenter.job_reports import analysis_reply, comparison_reply

__all__ = [
    "analysis_reply",
    "comparison_reply",
    "format_execution_reply",
    "profile_field_label",
]


def profile_field_label(section: Any, field: Any) -> str:
    """Readable name of a Profile field, e.g. 'Skills' or 'Basics · Email'."""

    def words(value: Any) -> str:
        return str(value or "").replace("_", " ").strip().capitalize()

    section_text, field_text = words(section), words(field)
    if not field_text or field_text.lower() == section_text.lower():
        return section_text
    return f"{section_text} · {field_text}" if section_text else field_text


_STAGES = {
    "zh": {
        "interested": "感兴趣",
        "applied": "已投递",
        "interview": "面试中",
        "offer": "Offer",
        "rejected": "已拒绝",
    },
    "en": {
        "interested": "Interested",
        "applied": "Applied",
        "interview": "Interview",
        "offer": "Offer",
        "rejected": "Rejected",
    },
}

_TEXT = {
    "zh": {
        "added": "已加入 Tracker（感兴趣）",
        "already_interested": "已经在 Tracker 里",
        "updated": "已移到「{stage}」",
        "unchanged": "已经是「{stage}」",
        "removed": "已从 Tracker 删除",
        "not_found": "没有找到这条记录",
        "failed": "没有成功",
        "profile": "已更新 Profile：",
        "no_profile_change": "Profile 没有需要更改的地方。",
        "nothing": "没有找到可以操作的记录。",
        "field": "{label}：{old} → {new}",
        "empty": "（空）",
    },
    "en": {
        "added": "added to the Tracker (Interested)",
        "already_interested": "already in the Tracker",
        "updated": "moved to {stage}",
        "unchanged": "already at {stage}",
        "removed": "removed from the Tracker",
        "not_found": "record not found",
        "failed": "failed",
        "profile": "Profile updated:",
        "no_profile_change": "Nothing in the Profile needed to change.",
        "nothing": "No matching records were found.",
        "field": "{label}: {old} → {new}",
        "empty": "(empty)",
    },
}


def _short(value: Any, empty: str) -> str:
    if value in (None, "", [], {}):
        return empty
    if isinstance(value, list):
        value = ", ".join(str(item) for item in value)
    text = str(value).replace("\n", " ")
    return text if len(text) <= 80 else text[:77] + "…"


def format_execution_reply(tool_name: str, result: dict[str, Any], language: str = "en") -> str:
    """Summarize a write action's result in the user's language."""

    lang = "zh" if language == "zh" else "en"
    text = _TEXT[lang]
    data = result.get("data") or {}
    stage = _STAGES[lang].get(str(data.get("stage") or ""), str(data.get("stage") or ""))
    results = data.get("results")
    if isinstance(results, list):
        lines = []
        for item in results[:25]:
            if not isinstance(item, dict):
                continue
            name = " — ".join(
                part for part in (item.get("company"), item.get("title")) if part
            ) or str(item.get("job_id") or item.get("application_id") or "")
            status = str(item.get("status") or "")
            outcome = text.get(status, status).format(stage=stage)
            if status == "failed" and item.get("error"):
                outcome += f"（{item['error']}）" if lang == "zh" else f" ({item['error']})"
            lines.append(f"- {name}：{outcome}" if lang == "zh" else f"- {name}: {outcome}")
        return "\n".join(lines) or text["nothing"]
    changes = data.get("changes")
    if isinstance(changes, list):
        if not changes:
            return text["no_profile_change"]
        lines = [text["profile"]]
        for change in changes[:25]:
            lines.append(
                "- "
                + text["field"].format(
                    label=profile_field_label(change.get("section"), change.get("field")),
                    old=_short(change.get("old"), text["empty"]),
                    new=_short(change.get("new"), text["empty"]),
                )
            )
        return "\n".join(lines)
    return str(result.get("summary") or ("完成。" if lang == "zh" else "Done."))
