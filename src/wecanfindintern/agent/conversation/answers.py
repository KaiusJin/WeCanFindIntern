"""Turn a free-text chat message into the resume value a waiting interrupt expects.

Buttons and forms in the UI send structured values directly; this is only for
the case where the user answers by typing.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.agent.conversation.router import APPROVE, is_short_answer
from wecanfindintern.agent.runtime.llm import structured
from wecanfindintern.domain.roles import ROLE_FAMILIES
from wecanfindintern.recommendations.scoped import SearchScope

DONE = re.compile(
    r"^\s*(done|stop|enough|that's all|no more|thanks|够了|不用了|结束|就这样|停|谢谢)",
    re.IGNORECASE,
)


class QuestionAnswers(BaseModel):
    answers: dict[str, str] = Field(
        default_factory=dict, description="question id → the user's answer; omit unanswered."
    )


class LessLike(BaseModel):
    id: str
    reason: Literal["company", "role", "work_mode", "other"] = "other"


class FeedbackAnswer(BaseModel):
    done: bool = Field(default=False, description="True if the user wants to stop.")
    more_like: list[str] = Field(default_factory=list, description="job_id values.")
    less_like: list[LessLike] = Field(default_factory=list)


class ScopeAnswer(BaseModel):
    scope: SearchScope


def _choice_value(text: str, options: list[dict[str, Any]]) -> dict[str, Any] | None:
    stripped = text.strip()
    if stripped.isdigit():
        index = int(stripped) - 1
        if 0 <= index < len(options):
            return {"choice": options[index].get("id")}
    lowered = stripped.lower()
    for option in options:
        label = str(option.get("label") or "").lower()
        if label and (label == lowered or label in lowered):
            return {"choice": option.get("id")}
    return None


async def resume_value_from_text(
    deps: AgentDeps, waiting: dict[str, Any], text: str
) -> dict[str, Any]:
    kind = waiting.get("kind")
    payload = waiting.get("payload") or {}
    if kind == "approval":
        if is_short_answer(text, APPROVE):
            return {"approve_all": True}
        return {"approved": [], "note": text}
    if kind == "choice":
        options = payload.get("options") or []
        return _choice_value(text, options) or {"choice": None, "text": text}
    if kind == "questions":
        questions = payload.get("questions") or []
        if len(questions) == 1:
            return {"answers": {str(questions[0].get("id")): text}, "text": text}
        if questions:
            parsed = await structured(
                deps,
                QuestionAnswers,
                system=(
                    "Map the user's reply onto the open questions. Copy the user's words; "
                    "do not invent answers. Leave out questions the reply does not answer."
                ),
                user=(
                    "Questions:\n"
                    + json.dumps(questions, ensure_ascii=False)
                    + f"\n\nUser reply: {text}"
                ),
            )
            ids = {str(question.get("id")) for question in questions}
            answers = {key: value for key, value in parsed.answers.items() if key in ids}
            return {"answers": answers, "text": text}
    if kind == "feedback":
        items = payload.get("items") or []
        if not items or is_short_answer(text, DONE):
            return {"done": True, "text": text}
        parsed = await structured(
            deps,
            FeedbackAnswer,
            system=(
                "The user reacts to a list of recommended jobs. Return which jobs they want "
                "more like and which less like, copying job_id exactly. For less_like, the "
                "reason is 'company', 'role' or 'work_mode' when they say which part they "
                "dislike, else 'other'. Set done when they want to stop."
            ),
            user="Jobs:\n" + json.dumps(items, ensure_ascii=False) + f"\n\nUser reply: {text}",
        )
        ids = {str(item.get("job_id")) for item in items}
        return {
            "done": parsed.done,
            "more_like": [job_id for job_id in parsed.more_like if job_id in ids],
            "less_like": [entry.model_dump() for entry in parsed.less_like if entry.id in ids],
            "text": text,
        }
    if kind == "scope":
        if is_short_answer(text, APPROVE):
            return {}
        parsed = await structured(
            deps,
            ScopeAnswer,
            system=(
                "Update the job search scope from the user's reply. Keep fields they did "
                "not mention. role_families must use: " + ", ".join(ROLE_FAMILIES) + "."
            ),
            user="Current scope:\n"
            + json.dumps(payload.get("scope") or {}, ensure_ascii=False)
            + f"\n\nUser reply: {text}",
        )
        return {"scope": parsed.scope.model_dump(mode="json")}
    return {"text": re.sub(r"\s+", " ", text).strip()}
