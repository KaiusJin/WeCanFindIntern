"""Shared HTTP Server-Sent Events (SSE) gateway adapter.

Orchestration layers (``agent.orchestrator``, ``cover_letter.service``,
``interview.service``) stay protocol-agnostic and emit plain Python dicts or
invoke stage callbacks. This module owns the HTTP transport framing
(``data: <json>\\n\\n``, ``text/event-stream`` headers, queue bridging, and
error-event serialization).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any, TypeVar

from fastapi.responses import StreamingResponse

T = TypeVar("T")

SSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-store",
    "X-Accel-Buffering": "no",
}


def format_sse(event: Mapping[str, Any]) -> str:
    """Encode a single JSON-serializable event mapping as an SSE frame."""
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def sse_response(stream: AsyncIterator[str]) -> StreamingResponse:
    """Wrap an async stream of formatted SSE frames into a FastAPI response."""
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


def async_event_sse(
    events: AsyncIterator[Mapping[str, Any]],
    *,
    on_error: Callable[[Exception], Mapping[str, Any]] | None = None,
) -> StreamingResponse:
    """Adapt a protocol-agnostic async event iterator into an SSE response."""

    async def frame_stream() -> AsyncIterator[str]:
        try:
            async for event in events:
                yield format_sse(event)
        except Exception as error:
            if on_error is None:
                raise
            yield format_sse(on_error(error))

    return sse_response(frame_stream())


def threaded_stage_sse(
    work: Callable[[Callable[..., None]], T],
    *,
    serialize_done: Callable[[T], Mapping[str, Any]],
    poll_interval: float = 0.25,
) -> StreamingResponse:
    """Run blocking work in a worker thread while streaming stage callbacks as SSE."""

    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def on_stage(stage: str, **detail: object) -> None:
        loop.call_soon_threadsafe(
            queue.put_nowait,
            {"type": "stage", "stage": stage, **detail},
        )

    async def frame_stream() -> AsyncIterator[str]:
        task = asyncio.create_task(asyncio.to_thread(work, on_stage))
        while not task.done():
            try:
                event = await asyncio.wait_for(queue.get(), timeout=poll_interval)
            except asyncio.TimeoutError:
                continue
            yield format_sse(event)

        result = await task
        while not queue.empty():
            yield format_sse(queue.get_nowait())
        yield format_sse(serialize_done(result))

    return sse_response(frame_stream())
