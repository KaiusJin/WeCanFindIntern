"""In-process domain event bus.

Publishers and subscribers agree only on an event type string and a payload
mapping, so a context can announce a change (for example a Tracker stage
change) without importing the contexts that react to it. The composition root
wires subscribers at startup.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DomainEvent:
    type: str
    payload: Mapping[str, Any]
    occurred_at: datetime = field(default_factory=lambda: datetime.now(UTC))


Handler = Callable[[DomainEvent], Awaitable[None] | None]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, event_type: str, handler: Handler) -> None:
        self._handlers[event_type].append(handler)

    def clear(self) -> None:
        self._handlers.clear()

    async def publish(self, event_type: str, payload: Mapping[str, Any]) -> None:
        """Deliver to every handler; a failing handler never breaks the publisher."""

        event = DomainEvent(type=event_type, payload=dict(payload))
        for handler in list(self._handlers.get(event_type, ())):
            try:
                result = handler(event)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                logger.exception("Event handler failed: type=%s", event_type)

    def publish_nowait(self, event_type: str, payload: Mapping[str, Any]) -> None:
        """Schedule delivery on the running loop; drop silently when there is none."""

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self.publish(event_type, payload))


# One bus per process. Tests call ``event_bus.clear()``.
event_bus = EventBus()
