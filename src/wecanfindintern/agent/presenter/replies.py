"""Deterministic reply formatters and LLM reply prompt composition."""

from __future__ import annotations

import json
import re
from typing import Any

from wecanfindintern.agent.memory.manager import render_context_sections
from wecanfindintern.agent.memory.models import WorkingContext
from wecanfindintern.agent.planner.llm_planner import _context_text
from wecanfindintern.agent.tools import summarize_for_llm


def _tool_result_summary(name: str, result: dict[str, Any]) -> str:
    """Give deep job analyses enough room to support the final Agent answer."""

    limit = 3600 if name == "analyse_job" else 2200
    return summarize_for_llm(result, limit=limit)


def _tool_feedback(name: str, result: dict[str, Any]) -> str:
    """Compact tool result text fed back to the planner next round."""

    feedback = f"{name}: {result.get('summary', '')} | {_tool_result_summary(name, result)}"
    if name == "propose_profile_update":
        payload = (result.get("data") or {}).get("payload")
        if payload is not None:
            feedback += "\npayload: " + json.dumps(payload, ensure_ascii=False)[:4000]
    return feedback


DENY_PATTERNS = re.compile(
    r"^(no|nope|n|deny|reject|cancel|stop|dont|don't|not now|算了|不了|"
    r"拒绝|取消|不要|不|否|停)\b.*$",
    re.IGNORECASE,
)

GENERIC_RECOMMEND_INTENT = re.compile(
    r"^(?:(?:帮我|请|给我)?(?:推荐|找)(?:一些|几个|一下|合适的|适合我的)?"
    r"(?:waterlooworks|滑铁卢|公开)?(?:岗位|职位|工作)|"
    r"(?:please )?(?:recommend|suggest)(?: some)?(?: waterlooworks| public)? "
    r"(?:jobs?|roles?|positions?)(?: for me)?)$",
    re.IGNORECASE,
)

PERSONALIZED_RECOMMEND_INTENT = re.compile(
    r"(?:(?:哪个|哪些|什么).{0,16}(?:岗位|职位|工作).{0,16}(?:最)?适合我|"
    r"(?:最)?适合我.{0,16}(?:岗位|职位|工作)|"
    r"which .{0,24}(?:job|role|position).{0,24}(?:best|fit|suit).{0,16}(?:me|my)|"
    r"best .{0,16}(?:job|role|position).{0,16}(?:for me|for my profile))",
    re.IGNORECASE,
)

ADD_INTO_TRACKER_INTENT = re.compile(
    r"(?is)(?:"
    r"\b(?:add|save|bookmark)\b.{0,80}\b(?:interested|tracker)\b|"
    r"\b(?:interested|tracker)\b.{0,40}\b(?:add|save|bookmark)\b|"
    r"(?:加|添加|加入|放到|放入|收藏).{0,40}(?:interested|感兴趣|追踪)|"
    r"(?:interested|感兴趣|追踪).{0,20}(?:加|添加|加入|放到|放入|收藏)"
    r")"
)

DEICTIC_JOB_REFERENCE = re.compile(
    r"(?i)(?:\b(?:this|that)\s+(?:job|role|position)\b|\bit\b|"
    r"(?:这个|这份|该|那个|那份)(?:工作|岗位|职位)|(?:把|将)?它)"
)

COMPARE_JOBS_INTENT = re.compile(
    r"(?is)(?:\bcompare\b.{0,60}\b(?:jobs?|roles?|positions?)\b|"
    r"\bwhich\b.{0,40}\b(?:job|role|position)\b.{0,40}\b(?:better|best)\b|"
    r"\bwhich\s+(?:one\s+)?(?:is\s+)?(?:better|best)\b|"
    r"(?:比较|对比).{0,40}(?:工作|岗位|职位)|"
    r"(?:哪个|哪份).{0,30}(?:工作|岗位|职位).{0,20}(?:更好|最好|更适合)|"
    r"(?:哪个|哪份)(?:更好|最好|更适合我))"
)

ANALYSE_JOBS_INTENT = re.compile(
    r"(?is)(?:\b(?:analyse|analyze|evaluate|assess|review)\b.{0,60}"
    r"\b(?:jobs?|roles?|positions?|attachments?)\b|"
    r"\b(?:jobs?|roles?|positions?)\b.{0,60}"
    r"(?:fit|suitable|worth applying|strengths?|gaps?|risks?)\b|"
    r"^\s*(?:analyse|analyze|evaluate|assess|review)"
    r"(?:\s+(?:this|these|them|it|attached))?\s*[.!?]?\s*$|"
    r"(?:分析|解析|评估|评价|解读|看看).{0,50}(?:工作|岗位|职位)|"
    r"(?:工作|岗位|职位).{0,40}(?:适合我|值得申请|匹配度|优缺点|优势|缺口|风险)|"
    r"^\s*(?:分析|解析|评估|评价|解读|看看)(?:一下|下|这些?|它们?)?\s*[。！？]?\s*$)"
)



def _response_language(text: str) -> str:
    return "zh" if re.search(r"[\u4e00-\u9fff]", text) else "en"



def _approval_reply(user_message: str) -> str:
    """Deterministic approval copy avoids a redundant model round trip."""

    if re.search(r"[\u4e00-\u9fff]", user_message):
        return "已准备好这项更改，请检查确认内容后选择确认或取消。"
    return "The change is ready. Review the confirmation details, then confirm or cancel."



def _planner_failure_reply(user_message: str) -> str:
    """Public-safe fallback when both the initial and repair outputs are invalid."""

    if re.search(r"[\u4e00-\u9fff]", user_message):
        return "抱歉，我暂时无法完成你的请求。请重试一次或换一种说法；你的数据没有被更改。"
    return (
        "I'm sorry, I couldn't complete that request. Please try again or rephrase it; "
        "your data was not changed."
    )


def _tool_reply_failure(user_message: str) -> str:
    """Fallback when tools ran but the model could not summarize their results."""

    if re.search(r"[\u4e00-\u9fff]", user_message):
        return "我完成了能够执行的步骤，但暂时无法整理最终回复。请重试一次或换一种说法。"
    return (
        "I completed the steps I could, but I couldn't prepare the final response. "
        "Please try again or rephrase your request."
    )



def _compose_prompts(
    *,
    user_message: str,
    tool_summaries: list[str],
    context: dict[str, Any] | None,
    awaiting_approval: bool,
    working_context: WorkingContext | None = None,
    streaming: bool = False,
) -> tuple[str, str]:
    """Shared prompt pair for the JSON and streaming reply composers."""

    output_rule = (
        "Write the reply directly as plain text."
        if streaming
        else 'Output ONLY JSON: {"reply": string}.'
    )
    system_prompt = (
        "You are the AI Agent inside WeCanFindIntern. Use tool results to answer the "
        "user in a friendly way. Be honest about limitations: if a job "
        "description or profile field was missing, say it. Respond in the same language "
        "as the user's message. Never describe or promise UI elements: do NOT say that "
        "results, cards, or lists 'are shown below' or elsewhere — the interface may "
        "render structured results itself, and you cannot know what it shows. Search and "
        "recommendation results are already presented separately as structured job cards. "
        "Do not reproduce a numbered or bulleted job list, and do not repeat every job's "
        "title, company, location, deadline, source, or id. Still write a substantive "
        "answer that explains why the set was selected: discuss Profile skills and stated "
        "preferences actually supported by the tool evidence, recurring fit patterns, "
        "important gaps or unknowns, deadline or eligibility caveats, and practical next "
        "steps. Mention at most one specific role, only when it materially helps the "
        "analysis. Never claim Profile fit when only search filters were used. " + output_rule
    )
    user_prompt = (
        f"Attached jobs context: {_context_text(context)}\n\n"
        + (
            "\n\n".join(render_context_sections(working_context))
            if working_context is not None
            else ""
        )
        + "\n\n"
        f"User message: {user_message}\n\n"
        "Tool results:\n"
        + ("\n".join(f"- {item}" for item in tool_summaries) or "- (none)")
        + (
            "\n\nA confirmation is pending for write actions. Tell the user what will "
            "happen and how to confirm (buttons or 'yes'), or cancel ('no')."
            if awaiting_approval
            else ""
        )
    )
    return system_prompt, user_prompt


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

    chinese = _response_language(user_message) == "zh"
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


def format_execution_reply(tool_name: str, result: dict[str, Any]) -> str:
    """Deterministic confirmation result message (no extra LLM round-trip)."""

    summary = result.get("summary") or "Done."
    data = result.get("data") or {}
    results = data.get("results")
    if isinstance(results, list) and results:
        lines = [summary, ""]
        for item in results[:25]:
            if not isinstance(item, dict):
                continue
            label = item.get("title") or item.get("job_id") or item.get("application_id")
            status = item.get("status", "ok")
            detail = item.get("error") or item.get("stage") or ""
            lines.append(f"- {label}: {status}" + (f" ({detail})" if detail else ""))
        return "\n".join(lines)
    changes = data.get("changes")
    if isinstance(changes, list) and changes:
        lines = [summary, ""]
        for change in changes[:25]:
            section = change.get("section", "")
            field = change.get("field", "")
            old = change.get("old")
            new = change.get("new")
            lines.append(f"- {section}.{field}: {old!r} → {new!r}")
        return "\n".join(lines)
    return summary


