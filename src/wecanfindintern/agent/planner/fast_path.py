"""Deterministic fast-path intent routing and job reference resolution."""

from __future__ import annotations

import re
from typing import Any

from wecanfindintern.agent.models import AgentToolCall

APPROVE_PATTERNS = re.compile(
    r"^(yes|yeah|yep|y|confirm|confirmed|approve|go ahead|do it|ok|okay|sure|"
    r"fine|continue|执行|确认|同意|批准|好的|好|是|可以|继续|okay)\b.*$",
    re.IGNORECASE,
)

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



def _fast_recommend_plan(content: str) -> dict[str, Any] | None:
    """Bypass the planner for short, unambiguous recommendation requests."""

    text = re.sub(r"\s+", " ", content.strip())
    if len(text) > 160 or not (
        GENERIC_RECOMMEND_INTENT.fullmatch(text) or PERSONALIZED_RECOMMEND_INTENT.search(text)
    ):
        return None
    lowered = text.lower()
    source = "all"
    if "waterlooworks" in lowered or "waterloo work" in lowered or "滑铁卢" in text:
        source = "waterloo_work"
    elif "public" in lowered or "公开岗位" in text:
        source = "public"
    return {
        "reply": "",
        "tool_calls": [
            {
                "name": "recommend_jobs",
                "arguments": {
                    "source": source,
                    "exclude_tracked": True,
                    "use_semantic_retrieval": True,
                    # Deterministic hybrid ranking is the low-latency default.
                    # The planner may opt into LLM reranking when explicitly useful.
                    "use_llm_rerank": False,
                },
            }
        ],
    }


def _job_references_from_context(
    context: dict[str, Any] | None,
) -> list[dict[str, str]]:
    """Return canonical references for all explicitly attached jobs."""

    if not context:
        return []
    raw_jobs = context.get("jobs")
    if not isinstance(raw_jobs, list) or not raw_jobs:
        legacy_job = context.get("job") or context
        raw_jobs = [legacy_job] if isinstance(legacy_job, dict) else []
    references: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for job in raw_jobs:
        if not isinstance(job, dict) or not job.get("id"):
            continue
        source = str(job.get("source") or "public")
        if source not in {"public", "waterloo_work"}:
            source = "public"
        key = (source, str(job["id"]))
        if key in seen:
            continue
        seen.add(key)
        references.append({"job_id": key[1], "source": source})
    return references


def _job_reference_from_context(context: dict[str, Any] | None) -> dict[str, str] | None:
    """Return the first attached job for legacy single-job flows."""

    references = _job_references_from_context(context)
    return references[0] if references else None


def _fast_compare_jobs_plan(
    content: str, *, context: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Use all attached jobs for an unambiguous comparison request."""

    if not COMPARE_JOBS_INTENT.search(content):
        return None
    references = _job_references_from_context(context)
    if len(references) < 2:
        return None
    return {
        "reply": "",
        "tool_calls": [{"name": "compare_jobs", "arguments": {"jobs": references}}],
    }


def _fast_analyse_jobs_plan(
    content: str, *, context: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Call the single-job analysis tool once for every attached job."""

    if not ANALYSE_JOBS_INTENT.search(content):
        return None
    references = _job_references_from_context(context)
    if not references:
        return None
    return {
        "reply": "",
        "tool_calls": [
            {"name": "analyse_job", "arguments": {"job": reference}} for reference in references
        ],
    }



def _recommendation_analysis_calls(
    result: dict[str, Any], *, response_language: str = "en"
) -> list[dict[str, Any]]:
    """Return at most two single-job analysis calls in recommendation rank order."""

    data = result.get("data")
    if not isinstance(data, dict):
        return []
    targets = data.get("analysis_targets")
    if not isinstance(targets, list):
        recommendations = data.get("recommendations")
        targets = recommendations[:2] if isinstance(recommendations, list) else []
    calls: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for target in targets[:2]:
        if not isinstance(target, dict) or not target.get("job_id"):
            continue
        source = str(target.get("source") or "public")
        if source not in {"public", "waterloo_work"}:
            continue
        job_id = str(target["job_id"])
        key = (source, job_id)
        if key in seen:
            continue
        seen.add(key)
        calls.append(
            {
                "name": "analyse_job",
                "arguments": {
                    "job": {"job_id": job_id, "source": source},
                    "response_language": response_language,
                },
            }
        )
    return calls


def _jobs_from_tool_call(call: AgentToolCall) -> list[dict[str, Any]]:
    """Extract job candidates from one persisted read-tool result."""

    if call.status != "succeeded" or not isinstance(call.result, dict):
        return []
    data = call.result.get("data")
    if call.tool_name == "get_job_details" and isinstance(data, dict):
        return [data]
    if call.tool_name == "analyse_job" and isinstance(data, dict):
        analysis = data.get("analysis")
        return [analysis] if isinstance(analysis, dict) else []
    if call.tool_name == "recommend_jobs" and isinstance(data, dict):
        recommendations = data.get("recommendations")
        return recommendations if isinstance(recommendations, list) else []
    if call.tool_name == "compare_jobs" and isinstance(data, dict):
        ranked_jobs = data.get("ranked_jobs")
        return ranked_jobs if isinstance(ranked_jobs, list) else []
    if call.tool_name == "search_jobs" and isinstance(data, dict):
        candidates: list[dict[str, Any]] = []
        for source, rows in data.items():
            if not isinstance(rows, list):
                continue
            for row in rows:
                if isinstance(row, dict):
                    candidates.append({"source": source, **row})
        return candidates
    return []


def _normalized_reference_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", str(value or "").lower()).strip()


def _job_reference_from_recent_tools(
    content: str, tool_calls: list[AgentToolCall]
) -> dict[str, str] | None:
    """Resolve a follow-up job reference without issuing another job search.

    An explicitly named title/company is matched against the most recent
    persisted read results. A deictic reference ("this job"/"这个岗位") may use
    the first item only when the immediately relevant result was a ranked
    recommendation or a single-job detail result.
    """

    normalized_content = _normalized_reference_text(content)
    deictic = bool(DEICTIC_JOB_REFERENCE.search(content))
    for call in reversed(tool_calls):
        candidates = [row for row in _jobs_from_tool_call(call) if row.get("job_id")]
        if not candidates:
            continue

        scored: list[tuple[int, int, dict[str, Any]]] = []
        for index, candidate in enumerate(candidates):
            title = _normalized_reference_text(candidate.get("title"))
            company = _normalized_reference_text(
                candidate.get("company") or candidate.get("organization")
            )
            score = 0
            if title and title in normalized_content:
                score += 4
            if company and company in normalized_content:
                # Company identity disambiguates generic titles such as
                # "Cloud Engineering Intern" more strongly than a title substring.
                score += 6
            if score:
                scored.append((score, -index, candidate))
        if scored:
            scored.sort(reverse=True, key=lambda item: (item[0], item[1]))
            best = scored[0][2]
            return {
                "job_id": str(best["job_id"]),
                "source": str(best.get("source") or "public"),
            }

        if deictic and call.tool_name in {
            "recommend_jobs",
            "compare_jobs",
            "analyse_job",
            "get_job_details",
        }:
            best = candidates[0]
            return {
                "job_id": str(best["job_id"]),
                "source": str(best.get("source") or "public"),
            }
        # Do not look through older job result sets after the newest relevant
        # result failed to identify the user's target.
        return None
    return None


def _fast_add_into_tracker_plan(
    content: str,
    *,
    context: dict[str, Any] | None,
    recent_tool_calls: list[AgentToolCall],
) -> dict[str, Any] | None:
    """Reuse an existing job identity for an Interested follow-up action."""

    if not ADD_INTO_TRACKER_INTENT.search(content):
        return None
    reference = _job_reference_from_context(context)
    if reference is None:
        reference = _job_reference_from_recent_tools(content, recent_tool_calls)
    if reference is None:
        if DEICTIC_JOB_REFERENCE.search(content):
            reply = (
                "我还不能确定你指的是哪个岗位。请先 Attach 该岗位，或告诉我岗位名称和公司。"
                if re.search(r"[\u4e00-\u9fff]", content)
                else (
                    "I cannot tell which job you mean yet. Attach it first, or provide "
                    "the job title and company."
                )
            )
            return {"reply": reply, "tool_calls": []}
        return None
    return {
        "reply": "",
        "tool_calls": [{"name": "add_into_tracker", "arguments": {"jobs": [reference]}}],
    }



def _detect_decision(content: str) -> bool | None:
    text = content.strip().strip(".!?，。！？").strip()
    if not text:
        return None
    if APPROVE_PATTERNS.match(text) and len(text) <= 24:
        return True
    if DENY_PATTERNS.match(text) and len(text) <= 24:
        return False
    return None


