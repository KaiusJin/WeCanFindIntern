"""Lightweight unified asyncio TaskScheduler for periodic background maintenance."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ScheduledTaskStatus:
    name: str
    enabled: bool = True
    running: bool = False
    last_started_at: datetime | None = None
    last_finished_at: datetime | None = None
    last_error: str | None = None
    last_result: Any = None
    run_count: int = 0

    def payload(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "running": self.running,
            "last_started_at": self.last_started_at.isoformat() if self.last_started_at else None,
            "last_finished_at": (
                self.last_finished_at.isoformat() if self.last_finished_at else None
            ),
            "last_error": self.last_error,
            "last_result": self.last_result,
            "run_count": self.run_count,
        }


@dataclass(slots=True)
class _RegisteredTask:
    name: str
    coro_fn: Callable[[], Awaitable[Any]]
    interval_seconds: float | Callable[[ScheduledTaskStatus], float]
    initial_delay_seconds: float
    status: ScheduledTaskStatus
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    handle: asyncio.Task[None] | None = None


class TaskScheduler:
    """Manages non-overlapping periodic background tasks with on-demand triggers."""

    def __init__(self) -> None:
        self._tasks: dict[str, _RegisteredTask] = {}
        self._started = False

    def register(
        self,
        name: str,
        coro_fn: Callable[[], Awaitable[Any]],
        *,
        interval_seconds: float | Callable[[ScheduledTaskStatus], float],
        initial_delay_seconds: float = 0.0,
        enabled: bool = True,
    ) -> ScheduledTaskStatus:
        if name in self._tasks:
            raise ValueError(f"Task '{name}' is already registered")
        status = ScheduledTaskStatus(name=name, enabled=enabled)
        entry = _RegisteredTask(
            name=name,
            coro_fn=coro_fn,
            interval_seconds=interval_seconds,
            initial_delay_seconds=max(0.0, initial_delay_seconds),
            status=status,
        )
        self._tasks[name] = entry
        if self._started and enabled:
            entry.handle = asyncio.create_task(self._run_loop(entry), name=f"task:{name}")
        return status

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        for entry in self._tasks.values():
            if entry.status.enabled and entry.handle is None:
                entry.handle = asyncio.create_task(
                    self._run_loop(entry), name=f"task:{entry.name}"
                )

    async def stop(self) -> None:
        self._started = False
        handles = [entry.handle for entry in self._tasks.values() if entry.handle is not None]
        for handle in handles:
            handle.cancel()
        for handle in handles:
            with suppress(asyncio.CancelledError):
                await handle
        for entry in self._tasks.values():
            entry.handle = None

    def trigger(self, name: str) -> bool:
        entry = self._tasks.get(name)
        if entry is None or not entry.status.enabled or entry.status.running:
            return False
        entry.wake.set()
        return True

    def status(self, name: str) -> ScheduledTaskStatus | None:
        entry = self._tasks.get(name)
        return entry.status if entry is not None else None

    def all_statuses(self) -> dict[str, dict[str, Any]]:
        return {name: entry.status.payload() for name, entry in self._tasks.items()}

    async def _run_loop(self, entry: _RegisteredTask) -> None:
        if entry.initial_delay_seconds > 0:
            with suppress(TimeoutError):
                await asyncio.wait_for(entry.wake.wait(), timeout=entry.initial_delay_seconds)
            entry.wake.clear()

        while True:
            entry.status.running = True
            entry.status.last_started_at = datetime.now(UTC)
            entry.status.last_error = None
            try:
                entry.status.last_result = await entry.coro_fn()
                entry.status.run_count += 1
            except asyncio.CancelledError:
                entry.status.running = False
                raise
            except Exception as error:
                entry.status.last_error = f"{type(error).__name__}: {error}"
                logger.warning("Scheduled task '%s' failed: %s", entry.name, error)
            finally:
                entry.status.running = False
                entry.status.last_finished_at = datetime.now(UTC)

            if callable(entry.interval_seconds):
                delay = max(0.5, float(entry.interval_seconds(entry.status)))
            else:
                delay = max(0.5, float(entry.interval_seconds))
            with suppress(TimeoutError):
                await asyncio.wait_for(entry.wake.wait(), timeout=delay)
            entry.wake.clear()
