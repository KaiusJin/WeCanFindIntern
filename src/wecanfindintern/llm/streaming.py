"""Async bridge for synchronous provider text streams."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable, Iterator


async def iter_sync_stream(factory: Callable[[], Iterator[str]]) -> AsyncIterator[str]:
    """Consume a blocking ``Iterator[str]`` on a daemon thread and yield chunks asynchronously.

    Any exception raised by the producer is re-raised after all chunks queued before
    the failure have been yielded.
    """

    queue: asyncio.Queue[str | None] = asyncio.Queue()
    loop = asyncio.get_running_loop()
    errors: list[Exception] = []

    def produce() -> None:
        try:
            for chunk in factory():
                loop.call_soon_threadsafe(queue.put_nowait, chunk)
        except Exception as error:
            errors.append(error)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=produce, daemon=True).start()
    while True:
        chunk = await queue.get()
        if chunk is None:
            break
        yield chunk
    if errors:
        raise errors[0]


async def async_stream_text(
    *,
    provider: str,
    model_name: str,
    api_key: str,
    system_prompt: str,
    user_prompt: str,
    api_base: str | None = None,
    timeout_seconds: float = 120.0,
) -> AsyncIterator[str]:
    """Async counterpart to :func:`wecanfindintern.llm.gateway.stream_text`."""

    from wecanfindintern.llm.gateway import stream_text

    async for chunk in iter_sync_stream(
        lambda: stream_text(
            provider=provider,
            model_name=model_name,
            api_key=api_key,
            api_base=api_base,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            timeout_seconds=timeout_seconds,
        )
    ):
        yield chunk
