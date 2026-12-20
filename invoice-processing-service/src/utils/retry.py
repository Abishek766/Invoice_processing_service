"""Retry/backoff helpers shared by the external clients."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)


async def retry_async(
    operation: Callable[[], Awaitable[Any]],
    *,
    attempts: int = 3,
    initial_delay: float = 0.5,
    backoff_factor: float = 2.0,
    retry_on: tuple[type[BaseException], ...] = (Exception,),
) -> Any:
    """Execute `operation` with exponential backoff; re-raise the last failure."""
    delay = initial_delay
    last_exc: BaseException | None = None
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except retry_on as exc:  # noqa: PERF203 — retry semantics require the loop
            last_exc = exc
            logger.warning(
                "attempt %s/%s failed (%s: %s); retrying in %.1fs",
                attempt, attempts, type(exc).__name__, exc, delay,
            )
            if attempt == attempts:
                break
            await asyncio.sleep(delay)
            delay *= backoff_factor
    assert last_exc is not None
    raise last_exc
