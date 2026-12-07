"""Deterministic Markdown report formatters for job comparisons and deep analyses."""

from __future__ import annotations

import re
from typing import Any

_COMPARE_TEXT = {
    "zh": {
        "empty": "暂时没有足够的职位数据完成比较。",
        "winner": (
            "综合来看，**{title} — {company}** 更适合你（匹配度 {score}/100，置信度 {conf}）。"
        ),
        "tie": "这 {n} 个岗位的匹配度很接近（最高 {score}/100），没有明显的赢家。",
        "why": "主要原因：",
        "header": "| # | 岗位 | 地点 · 方式 | 截止 | 匹配度 | 说明 |",
        "skills": "匹配技能：{skills}",
        "no_skills": "暂无直接技能匹配",
        "close": "差距很小；团队、薪酬、实习时间等信息可能改变最终选择。",
        "thin": (
            "你的 Profile 里可用的技能和经历很少，匹配度主要来自岗位标题和发布时间。"
            "补充 Profile 后对比会更可靠。"
        ),
        "conf": {"high": "高", "medium": "中", "low": "低"},
        "pref": {
            "role_preference": "目标岗位方向",
            "location_preference": "目标地点",
            "work_mode_preference": "办公模式偏好",
            "opportunity_fit": "实习或早期职业阶段",
            "early_career_role": "早期职业岗位级别",
        },
        "pref_line": "符合偏好：{items}",
        "skill_line": "与 Profile 技能直接匹配：{skills}",
        "runner_expired": "其他岗位已经过期，而这个岗位仍可申请",
        "fallback": "它的综合匹配信号最高，但目前直接证据有限",
        "penalty": {"stale": "发布较久", "senior_role": "偏资深", "expired": "已截止"},
        "none": "未注明",
        "sep": "；",
        "mode": {"remote": "远程", "hybrid": "混合", "onsite": "现场", "unknown": "方式未知"},
    },
    "en": {
        "empty": "There is not enough job data to complete the comparison.",
        "winner": (
            "Overall, **{title} — {company}** is the better fit ({score}/100; {conf} confidence)."
        ),
        "tie": "These {n} jobs score about the same (best {score}/100); there is no clear winner.",
        "why": "Why:",
        "header": "| # | Role | Location · mode | Deadline | Fit | Notes |",
        "skills": "skills: {skills}",
        "no_skills": "no direct skill matches",
        "close": "The gap is small; team, pay or term details could change the choice.",
        "thin": (
            "Your Profile has few skills or experiences to match, so scores mostly reflect the job "
            "title and posting age. Filling in the Profile makes comparisons more reliable."
        ),
        "conf": {"high": "high", "medium": "medium", "low": "low"},
        "pref": {
            "role_preference": "target role",
            "location_preference": "target location",
            "work_mode_preference": "preferred work mode",
            "opportunity_fit": "opportunity type",
            "early_career_role": "early-career level",
        },
        "pref_line": "Preference matches: {items}",
        "skill_line": "Direct Profile skill matches: {skills}",
        "runner_expired": "the other roles are expired while this one is still open",
        "fallback": "it has the strongest overall signals, but direct evidence is limited",
        "penalty": {
            "stale": "posted a while ago",
            "senior_role": "senior level",
            "expired": "expired",
        },
        "none": "not listed",
        "sep": "; ",
        "mode": {
            "remote": "remote",
            "hybrid": "hybrid",
            "onsite": "on-site",
            "unknown": "mode unknown",
        },
    },
}


def _cell(value: Any) -> str:
    return str(value).replace("|", "/").replace("\n", " ").strip()


def comparison_reply(result: dict[str, Any], user_message: str) -> str:
    """Render the compare tool's evidence without another model call."""

    text = _COMPARE_TEXT["zh" if re.search(r"[\u4e00-\u9fff]", user_message) else "en"]
    data = result.get("data") or {}
    ranked = data.get("ranked_jobs") or []
    if not ranked:
        return text["empty"]
    winner = ranked[0]
    score = winner.get("fit_score", 0)
    tie = len(ranked) > 1 and all(row.get("fit_score", 0) == score for row in ranked)
    if tie:
        lines = [text["tie"].format(n=len(ranked), score=score)]
    else:
        conf = text["conf"].get(data.get("confidence") or "low", data.get("confidence") or "")
        lines = [
            text["winner"].format(
                title=winner.get("title") or "Untitled role",
                company=winner.get("company") or "Unknown company",
                score=score,
                conf=conf,
            )
        ]
        reasons = []
        matched = winner.get("matched_skills") or []
        if matched:
            reasons.append(text["skill_line"].format(skills=", ".join(matched[:8])))
        signals = winner.get("matched_signals") or {}
        prefs = [label for key, label in text["pref"].items() if signals.get(key)]
        if prefs:
            reasons.append(text["pref_line"].format(items="、".join(prefs)))
        if not winner.get("expired") and all(row.get("expired") for row in ranked[1:]):
            reasons.append(text["runner_expired"])
        if not reasons:
            reasons.append(text["fallback"])
        lines += ["", text["why"], *(f"- {reason}" for reason in reasons)]

    lines += ["", text["header"], "|---|---|---|---|---|---|"]
    for row in ranked:
        notes = [text["penalty"].get(key, key) for key in (row.get("penalties") or {})]
        if row.get("expired"):
            notes.append(text["penalty"]["expired"])
        skills = row.get("matched_skills") or []
        notes.append(
            text["skills"].format(skills=", ".join(skills[:4])) if skills else text["no_skills"]
        )
        place = " · ".join(
            part
            for part in (
                row.get("location"),
                text["mode"].get(str(row.get("work_mode") or "unknown"), row.get("work_mode")),
            )
            if part
        )
        lines.append(
            f"| {row.get('rank')} | {_cell(row.get('title') or 'Untitled role')} — "
            f"{_cell(row.get('company') or '')} | {_cell(place)} | "
            f"{_cell(row.get('application_deadline') or text['none'])} | "
            f"{row.get('fit_score', 0)} | {_cell(text['sep'].join(notes))} |"
        )
    if data.get("close_call") and not tie:
        lines += ["", text["close"]]
    if not any(row.get("matched_skills") for row in ranked):
        lines += ["", text["thin"]]
    return "\n".join(lines)


def analysis_reply(
    results: list[dict[str, Any]], user_message: str, *, failed_count: int = 0
) -> str:
    """Render successful analyse_job results without another model call."""

    analyses: list[dict[str, Any]] = []
    for result in results:
        data = result.get("data") if isinstance(result, dict) else None
        analysis = data.get("analysis") if isinstance(data, dict) else None
        if isinstance(analysis, dict):
            analyses.append(analysis)

    chinese = bool(re.search(r"[\u4e00-\u9fff]", user_message))
    if not analyses:
        return (
            "职位分析没有返回可用结果，请稍后重试。"
            if chinese
            else "The job analysis did not return a usable result. Please try again."
        )

    recommendation_labels = {
        "zh": {
            "apply": "值得申请",
            "consider": "可以考虑",
            "skip": "不建议申请",
            "insufficient_information": "信息不足",
        },
        "en": {
            "apply": "Apply",
            "consider": "Consider applying",
            "skip": "Skip",
            "insufficient_information": "Insufficient information",
        },
    }
    match_labels = {
        "zh": {"matched": "匹配", "partial": "部分匹配", "gap": "缺口", "unknown": "未知"},
        "en": {"matched": "matched", "partial": "partial", "gap": "gap", "unknown": "unknown"},
    }
    risk_labels = {
        "zh": {
            "seniority": "职级",
            "work_authorization": "签证／工作授权",
            "location": "地点／办公模式",
            "deadline": "截止时间",
        },
        "en": {
            "seniority": "Seniority",
            "work_authorization": "Visa / work authorization",
            "location": "Location / work mode",
            "deadline": "Deadline",
        },
    }
    fallback_labels = {
        "zh": {
            "fallback_missing_jd": "缺少完整 JD，以下结论只基于现有结构化职位信息。",
            "fallback_unconfigured": "深度语义分析模型尚未配置，以下结论只基于结构化匹配证据。",
            "fallback_failed": "深度语义分析本次失败，以下是可用的结构化匹配证据。",
        },
        "en": {
            "fallback_missing_jd": (
                "The complete JD is missing; this result uses structured job data only."
            ),
            "fallback_unconfigured": (
                "The semantic analysis model is not configured; this result uses "
                "structured evidence only."
            ),
            "fallback_failed": (
                "The semantic analysis failed this time; this result uses the available "
                "structured evidence."
            ),
        },
    }
    language = "zh" if chinese else "en"

    def add_list(lines: list[str], heading: str, values: Any, *, limit: int = 10) -> None:
        rows = [str(value).strip() for value in (values or [])[:limit] if str(value).strip()]
        if not rows:
            return
        lines.extend(["", f"**{heading}**", *(f"- {row}" for row in rows)])

    def more(rows: list[str], total: int) -> None:
        if total > len(rows):
            extra = total - len(rows)
            rows.append(f"另有 {extra} 项" if chinese else f"{extra} more")

    lines: list[str] = []
    if len(analyses) > 1:
        lines.append(
            f"已完成 {len(analyses)} 个职位的深度分析。"
            if chinese
            else f"Completed deep analysis for {len(analyses)} jobs."
        )

    for index, analysis in enumerate(analyses, start=1):
        title = analysis.get("title") or ("未命名职位" if chinese else "Untitled role")
        company = analysis.get("company") or ("未知公司" if chinese else "Unknown company")
        if lines:
            lines.append("")
        prefix = f"{index}. " if len(analyses) > 1 else ""
        lines.append(f"## {prefix}{title} — {company}")

        status = str(analysis.get("analysis_status") or "")
        fallback = fallback_labels[language].get(status)
        if fallback:
            lines.extend(["", f"> {fallback}"])

        recommendation = recommendation_labels[language].get(
            str(analysis.get("recommendation")),
            str(analysis.get("recommendation") or ("信息不足" if chinese else "Unknown")),
        )
        reason = str(analysis.get("recommendation_reason") or "").strip()
        lines.extend(["", f"**{'结论' if chinese else 'Recommendation'}：{recommendation}**"])
        if reason:
            lines.append(reason)
        if analysis.get("fit_score") is not None:
            lines.append(
                f"结构化匹配信号：{analysis['fit_score']}/100（不是录用概率）"
                if chinese
                else (
                    f"Structured fit signal: {analysis['fit_score']}/100 (not a hiring probability)"
                )
            )

        role_summary = str(analysis.get("role_summary") or "").strip()
        if role_summary:
            lines.extend(["", f"**{'岗位概览' if chinese else 'Role overview'}**", role_summary])
        add_list(
            lines,
            "核心职责" if chinese else "Core responsibilities",
            analysis.get("core_responsibilities"),
            limit=4,
        )
        add_list(
            lines,
            "Profile 匹配优势" if chinese else "Profile strengths",
            analysis.get("profile_strengths"),
            limit=5,
        )

        kinds = {
            "must_have_requirements": "必须" if chinese else "must",
            "preferred_requirements": "加分" if chinese else "nice to have",
            "implicit_requirements": "隐含" if chinese else "implied",
        }
        known_rows: list[str] = []
        unknown_names: list[str] = []
        for key, kind in kinds.items():
            for row in analysis.get(key) or []:
                if not isinstance(row, dict) or not row.get("requirement"):
                    continue
                match = str(row.get("profile_match") or "unknown")
                if match == "unknown":
                    unknown_names.append(str(row["requirement"]))
                    continue
                label = match_labels[language].get(match, match)
                rationale = str(row.get("rationale") or "").strip()
                sep = "：" if chinese else ": "
                known_rows.append(
                    f"**{row['requirement']}**（{kind} · {label}）"
                    if chinese
                    else f"**{row['requirement']}** ({kind} · {label})"
                )
                if rationale:
                    known_rows[-1] += sep + rationale
        if known_rows or unknown_names:
            lines.extend(["", f"**{'要求对照' if chinese else 'Requirements'}**"])
            lines.extend(f"- {row}" for row in known_rows[:8])
            if unknown_names:
                count = len(unknown_names)
                lines.append(
                    f"- 另有 {count} 项要求在 Profile 里暂无证据，补全 Profile 后再分析会更准。"
                    if chinese
                    else f"- {count} requirement(s) have no evidence in the Profile yet; "
                    "fill in the Profile for a sharper analysis."
                )

        impacts = {
            "zh": {"high": "影响大", "medium": "影响中等", "low": "影响小"},
            "en": {"high": "high impact", "medium": "medium impact", "low": "low impact"},
        }
        gaps = [
            row
            for row in analysis.get("gaps") or []
            if isinstance(row, dict) and row.get("gap") and row.get("impact") in impacts["en"]
        ]
        if gaps:
            lines.extend(["", f"**{'差距' if chinese else 'Gaps'}**"])
            for gap in gaps[:5]:
                lines.append(
                    f"- {gap['gap']}（{impacts[language][gap['impact']]}）"
                    if chinese
                    else f"- {gap['gap']} ({impacts[language][gap['impact']]})"
                )

        risks = analysis.get("risks") or {}
        concerns: list[str] = []
        unclear: list[str] = []
        for key in ("seniority", "work_authorization", "location", "deadline"):
            risk = risks.get(key)
            if not isinstance(risk, dict):
                continue
            if risk.get("status") == "concern":
                concerns.append(
                    f"**{risk_labels[language][key]}**：{risk.get('finding') or ''}"
                    if chinese
                    else f"**{risk_labels[language][key]}**: {risk.get('finding') or ''}"
                )
            elif risk.get("status") == "unknown":
                unclear.append(risk_labels[language][key])
        if concerns or unclear:
            lines.extend(["", f"**{'风险' if chinese else 'Risks'}**"])
            lines.extend(f"- {row}" for row in concerns)
            if unclear:
                lines.append(
                    f"- 未能确认：{'、'.join(unclear)}"
                    if chinese
                    else f"- Could not confirm: {', '.join(unclear)}"
                )

        unknowns = [str(v).strip() for v in analysis.get("unknowns") or [] if str(v).strip()]
        if unknowns:
            shown = unknowns[:5]
            more(shown, len(unknowns))
            add_list(lines, "申请前确认" if chinese else "Check before applying", shown)

    if failed_count:
        lines.extend(
            [
                "",
                f"另有 {failed_count} 个职位分析失败；已保留上面的成功结果。"
                if chinese
                else (
                    f"{failed_count} additional job analysis failed; the successful "
                    "results are preserved above."
                ),
            ]
        )
    return "\n".join(lines)
