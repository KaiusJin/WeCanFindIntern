"""Deterministic Markdown report formatters for job comparisons and deep analyses."""

from __future__ import annotations

import re
from typing import Any


def comparison_reply(result: dict[str, Any], user_message: str) -> str:
    """Render the compare tool's evidence without another model call."""

    data = result.get("data") or {}
    ranked = data.get("ranked_jobs") or []
    if not ranked:
        return (
            "暂时没有足够的职位数据完成比较。"
            if re.search(r"[\u4e00-\u9fff]", user_message)
            else "There is not enough job data to complete the comparison."
        )
    winner = ranked[0]
    title = winner.get("title") or "Untitled role"
    company = winner.get("company") or "Unknown company"
    score = winner.get("fit_score", 0)
    matched = winner.get("matched_skills") or []
    close_call = bool(data.get("close_call"))
    confidence = data.get("confidence") or "low"

    if re.search(r"[\u4e00-\u9fff]", user_message):
        reasons = []
        if matched:
            reasons.append(f"与 Profile 技能直接匹配：{', '.join(matched[:8])}")
        signals = winner.get("matched_signals") or {}
        preference_labels = {
            "role_preference": "目标岗位方向",
            "location_preference": "目标地点",
            "work_mode_preference": "办公模式偏好",
            "opportunity_fit": "实习或早期职业阶段",
            "early_career_role": "早期职业岗位级别",
        }
        matched_preferences = [
            label for key, label in preference_labels.items() if signals.get(key)
        ]
        if matched_preferences:
            reasons.append("符合偏好：" + "、".join(matched_preferences))
        if not winner.get("expired") and len(ranked) > 1 and ranked[1].get("expired"):
            reasons.append("第二名已经过期，而这个岗位仍可申请")
        if not reasons:
            reasons.append("它的综合匹配信号最高，但目前直接证据有限")
        confidence_label = {"high": "高", "medium": "中", "low": "低"}.get(confidence, confidence)
        lines = [
            f"综合来看，**{title} — {company}** 更适合你"
            f"（匹配度 {score}/100，置信度 {confidence_label}）。",
            "",
            "主要原因：",
            *(f"- {reason}" for reason in reasons),
            "",
            "对比排名：",
        ]
        for row in ranked:
            skills = ", ".join((row.get("matched_skills") or [])[:5]) or "暂无直接技能匹配"
            lines.append(
                f"- #{row.get('rank')} **{row.get('title') or 'Untitled role'} — "
                f"{row.get('company') or 'Unknown company'}**：{row.get('fit_score', 0)}/100；"
                f"{skills}"
            )
        if close_call:
            lines.extend(["", "两个岗位差距很小；团队、薪酬等缺失信息可能改变最终选择。"])
        return "\n".join(lines)

    reasons = []
    if matched:
        reasons.append("Direct Profile skill matches: " + ", ".join(matched[:8]))
    signals = winner.get("matched_signals") or {}
    preference_labels = {
        "role_preference": "target role",
        "location_preference": "target location",
        "work_mode_preference": "preferred work mode",
        "opportunity_fit": "opportunity type",
        "early_career_role": "early-career level",
    }
    matched_preferences = [label for key, label in preference_labels.items() if signals.get(key)]
    if matched_preferences:
        reasons.append("Preference matches: " + ", ".join(matched_preferences))
    if not winner.get("expired") and len(ranked) > 1 and ranked[1].get("expired"):
        reasons.append("The runner-up is expired while this role is still actionable")
    if not reasons:
        reasons.append("It has the strongest overall signals, but direct evidence is limited")
    lines = [
        f"Overall, **{title} — {company}** is the better fit "
        f"({score}/100; {confidence} confidence).",
        "",
        "Why:",
        *(f"- {reason}" for reason in reasons),
        "",
        "Ranking:",
    ]
    for row in ranked:
        skills = ", ".join((row.get("matched_skills") or [])[:5]) or "no direct skill matches"
        lines.append(
            f"- #{row.get('rank')} **{row.get('title') or 'Untitled role'} — "
            f"{row.get('company') or 'Unknown company'}**: {row.get('fit_score', 0)}/100; "
            f"{skills}"
        )
    if close_call:
        lines.extend(
            [
                "",
                "This is a close call; missing team or compensation details "
                "could change the choice.",
            ]
        )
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

    def add_requirements(
        lines: list[str], heading: str, values: Any, *, limit: int = 12
    ) -> None:
        rows = [row for row in (values or [])[:limit] if isinstance(row, dict)]
        if not rows:
            return
        lines.extend(["", f"**{heading}**"])
        for row in rows:
            requirement = row.get("requirement") or (
                "未命名要求" if chinese else "Unnamed requirement"
            )
            match = match_labels[language].get(
                str(row.get("profile_match")), row.get("profile_match")
            )
            rationale = row.get("rationale") or ""
            lines.append(
                f"- **{requirement}**（{match}）"
                if chinese
                else f"- **{requirement}** ({match})"
            )
            if row.get("jd_evidence"):
                lines.append(
                    f"  - JD 证据：{row['jd_evidence']}"
                    if chinese
                    else f"  - JD evidence: {row['jd_evidence']}"
                )
            profile_evidence = row.get("profile_evidence") or []
            if profile_evidence:
                evidence = (
                    "；".join(map(str, profile_evidence))
                    if chinese
                    else "; ".join(map(str, profile_evidence))
                )
                lines.append(
                    f"  - Profile 证据：{evidence}"
                    if chinese
                    else f"  - Profile evidence: {evidence}"
                )
            if rationale:
                lines.append(
                    f"  - 分析：{rationale}"
                    if chinese
                    else f"  - Assessment: {rationale}"
                )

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
                    f"Structured fit signal: {analysis['fit_score']}/100 "
                    "(not a hiring probability)"
                )
            )

        role_summary = str(analysis.get("role_summary") or "").strip()
        if role_summary:
            lines.extend(["", f"**{'岗位概览' if chinese else 'Role overview'}**", role_summary])
        add_list(
            lines,
            "核心职责" if chinese else "Core responsibilities",
            analysis.get("core_responsibilities"),
        )
        add_list(
            lines,
            "招聘重点" if chinese else "Hiring priorities",
            analysis.get("hiring_priorities"),
        )
        add_list(
            lines,
            "Profile 匹配优势" if chinese else "Profile strengths",
            analysis.get("profile_strengths"),
        )
        add_requirements(
            lines,
            "Must-have 要求" if chinese else "Must-have requirements",
            analysis.get("must_have_requirements"),
        )
        add_requirements(
            lines,
            "Preferred 要求" if chinese else "Preferred requirements",
            analysis.get("preferred_requirements"),
        )
        add_requirements(
            lines,
            "隐含要求" if chinese else "Implicit requirements",
            analysis.get("implicit_requirements"),
        )

        gaps = [row for row in (analysis.get("gaps") or [])[:12] if isinstance(row, dict)]
        if gaps:
            lines.extend(["", f"**{'差距' if chinese else 'Gaps'}**"])
            for gap in gaps:
                impact = gap.get("impact") or "unknown"
                detail = gap.get("evidence") or ""
                suffix = f"：{detail}" if chinese and detail else f": {detail}" if detail else ""
                lines.append(f"- **{gap.get('gap') or '-'}** [{impact}]{suffix}")

        risks = analysis.get("risks") or {}
        risk_rows = [
            (key, risks.get(key))
            for key in ("seniority", "work_authorization", "location", "deadline")
            if isinstance(risks.get(key), dict)
        ]
        if risk_rows:
            lines.extend(["", f"**{'风险检查' if chinese else 'Risk checks'}**"])
            for key, risk in risk_rows:
                status_text = f"{risk.get('status', 'unknown')}/{risk.get('severity', 'unknown')}"
                finding = risk.get("finding") or ""
                evidence = risk.get("evidence") or ""
                line = (
                    f"- **{risk_labels[language][key]}** [{status_text}]：{finding}"
                    if chinese
                    else f"- **{risk_labels[language][key]}** [{status_text}]: {finding}"
                )
                if evidence:
                    line += f"（证据：{evidence}）" if chinese else f" (Evidence: {evidence})"
                lines.append(line)

        add_list(
            lines,
            "仍需确认的信息" if chinese else "Unknowns to verify",
            analysis.get("unknowns"),
            limit=12,
        )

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
