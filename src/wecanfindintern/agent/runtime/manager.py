"""Turn execution decoupled from HTTP: background tasks, persisted events, replay."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from uuid import UUID

from wecanfindintern.agent.contracts import ToolError
from wecanfindintern.agent.models import AgentTurn, TurnKind
from wecanfindintern.agent.repository import AgentRepository
from wecanfindintern.agent.runtime.driver import public_error_text

logger = logging.getLogger(__name__)

_END = object()


class TurnBusyError(RuntimeError):
    """The session already has a running turn."""


class RecordingSink:
    """Persists, collects and broadcasts the events of one turn."""

    def __init__(self, manager: TurnManager, turn_id: UUID) -> None:
        self._manager = manager
        self.turn_id = turn_id
        self.seq = 0
        self.cards: list[dict[str, Any]] = []
        self.text_parts: list[str] = []
        self.language = "en"
        self._lock = asyncio.Lock()

    @property
    def text(self) -> str:
        return "".join(self.text_parts).strip()

    async def emit(self, event: dict[str, Any]) -> None:
        async with self._lock:
            self.seq += 1
            payload = {key: value for key, value in event.items() if key != "type"}
            record = {"seq": self.seq, "type": event["type"], **payload}
            if event["type"] == "card":
                self.cards.append(event["card"])
            elif event["type"] == "text_delta":
                self.text_parts.append(str(event.get("delta", "")))
            await self._manager.repo.append_turn_event(
                self.turn_id, self.seq, event["type"], payload
            )
            self._manager._broadcast(self.turn_id, record)


TurnWork = Callable[[RecordingSink], Awaitable[None]]


class TurnManager:
    def __init__(self, repo: AgentRepository) -> None:
        self.repo = repo
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
        self._session_turns: dict[UUID, UUID] = {}
        self._subscribers: dict[UUID, list[asyncio.Queue[Any]]] = {}

    def busy(self, session_id: UUID) -> bool:
        turn_id = self._session_turns.get(session_id)
        task = self._tasks.get(turn_id) if turn_id else None
        return task is not None and not task.done()

    async def start(self, session_id: UUID, kind: TurnKind, work: TurnWork) -> AgentTurn:
        if self.busy(session_id):
            raise TurnBusyError("A reply is still being prepared in this conversation.")
        turn = await self.repo.create_turn(session_id, kind)
        sink = RecordingSink(self, turn.id)
        self._session_turns[session_id] = turn.id
        self._subscribers.setdefault(turn.id, [])
        task = asyncio.create_task(self._run(turn, sink, work))
        self._tasks[turn.id] = task
        return turn

    async def wait(self, turn_id: UUID) -> None:
        task = self._tasks.get(turn_id)
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    async def cancel(self, turn_id: UUID) -> bool:
        task = self._tasks.get(turn_id)
        if task is None or task.done():
            return False
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return True

    async def shutdown(self) -> None:
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, turn: AgentTurn, sink: RecordingSink, work: TurnWork) -> None:
        status = "completed"
        error_text: str | None = None
        await sink.emit({"type": "turn.started", "turn_id": str(turn.id)})
        try:
            await work(sink)
        except asyncio.CancelledError:
            status = "cancelled"
            await _quiet(sink.emit({"type": "error", "status": 499, "detail": "Cancelled."}))
        except ToolError as error:
            status = "failed"
            error_text = f"{error.error_type}: {error}"
            language = sink.language
            await _quiet(
                sink.emit(
                    {
                        "type": "error",
                        "status": 422 if error.error_type == "llm_config_missing" else 502,
                        "detail": public_error_text(error.error_type, language),
                    }
                )
            )
        except Exception as error:
            status = "failed"
            error_text = f"{type(error).__name__}: {error}"
            logger.exception("Agent turn failed")
            await _quiet(
                sink.emit(
                    {
                        "type": "error",
                        "status": 502,
                        "detail": "The AI Agent could not complete this request. Please try again.",
                    }
                )
            )
        finally:
            await _quiet(self.repo.finish_turn(turn.id, status, error=error_text))  # type: ignore[arg-type]
            await _quiet(sink.emit({"type": "turn.finished", "status": status}))
            self._tasks.pop(turn.id, None)
            if self._session_turns.get(turn.session_id) == turn.id:
                self._session_turns.pop(turn.session_id, None)
            self._broadcast(turn.id, _END)
            self._subscribers.pop(turn.id, None)

    def _broadcast(self, turn_id: UUID, record: Any) -> None:
        for queue in list(self._subscribers.get(turn_id, ())):
            queue.put_nowait(record)

    async def events(self, turn_id: UUID, *, after: int = 0) -> AsyncIterator[dict[str, Any]]:
        """Replay persisted events after ``after``, then follow live ones."""

        queue: asyncio.Queue[Any] = asyncio.Queue()
        live = turn_id in self._tasks
        if live:
            self._subscribers.setdefault(turn_id, []).append(queue)
        try:
            last = after
            for record in await self.repo.list_turn_events(turn_id, after=after):
                last = record["seq"]
                yield record
            if not live:
                return
            while True:
                record = await queue.get()
                if record is _END:
                    return
                if record["seq"] <= last:
                    continue
                last = record["seq"]
                yield record
        finally:
            subscribers = self._subscribers.get(turn_id)
            if subscribers and queue in subscribers:
                subscribers.remove(queue)


async def _quiet(awaitable: Awaitable[Any]) -> None:
    try:
        await awaitable
    except Exception:  # pragma: no cover - best effort bookkeeping
        logger.exception("Turn bookkeeping failed")
