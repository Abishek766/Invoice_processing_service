"""Shared async HTTP transport for external clients: timeouts, retries, error wrapping.

Clients own invocation only — auth headers, timeouts, retries, response body
parsing. Business rules and validation live in `src/services/`.
"""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

import httpx

from src.utils.exceptions import ExternalServiceError
from src.utils.retry import retry_async

logger = logging.getLogger(__name__)

Transport = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


async def post_json(
    *,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: float,
    transport: Transport | None = None,
    retries: int = 3,
) -> dict[str, Any]:
    """POST JSON with retry/backoff; returns the parsed response body."""
    if transport is not None:
        return await transport(payload)

    async def _call() -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ExternalServiceError(f"{url} timed out after {timeout}s") from exc
        except httpx.HTTPError as exc:
            raise ExternalServiceError(f"{type(exc).__name__} calling {url}: {exc}") from exc
        if response.status_code >= 400:
            raise ExternalServiceError(
                f"{url} returned HTTP {response.status_code}: {response.text[:300]}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ExternalServiceError(f"{url} returned a non-JSON body: {exc}") from exc

    return await retry_async(_call, attempts=retries, retry_on=(ExternalServiceError,))
