"""LangGraph checkpoint store in its own SQLite file (``checkpoints.sqlite3``)."""

from __future__ import annotations

import logging
from contextlib import AsyncExitStack
from pathlib import Path

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

logger = logging.getLogger(__name__)


class CheckpointStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._stack: AsyncExitStack | None = None
        self.saver: BaseCheckpointSaver | None = None

    async def open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._stack = AsyncExitStack()
        self.saver = await self._stack.enter_async_context(
            AsyncSqliteSaver.from_conn_string(str(self.path))
        )

    async def close(self) -> None:
        if self._stack is not None:
            await self._stack.aclose()
        self._stack = None
        self.saver = None

    async def delete_threads(self, thread_ids: list[str]) -> None:
        if self.saver is None:
            return
        for thread_id in thread_ids:
            try:
                await self.saver.adelete_thread(thread_id)
            except Exception:  # pragma: no cover - cleanup is best effort
                logger.warning("Could not delete checkpoint thread %s", thread_id)
