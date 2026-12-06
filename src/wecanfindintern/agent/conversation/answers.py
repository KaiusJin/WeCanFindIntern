"""Turn a free-text chat message into the resume value a waiting interrupt expects.

Buttons and forms in the UI send structured values directly; this is only for
the case where the user answers by typing.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field

from wecanfindintern.agent.contracts import AgentDeps
from wecanfindintern.agent.conversation.router import APPROVE, is_short_answer
from wecanfindintern.agent.runtime.llm import structured


class QuestionAnswers(BaseModel):
    answers: dict[str, str] = Field(
        default_factory=dict, description="question id → the user's answer; omit unanswered."
    )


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
    return {"text": re.sub(r"\s+", " ", text).strip()}
