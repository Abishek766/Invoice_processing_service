"""Groq REST invocation (OpenAI-compatible chat completions) — transport only.

Used for model invocation: extraction JSON synthesis and invoice↔PO item
description matching. Response parsing into domain models stays in services.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from src.clients.base_client import Transport, post_json
from src.config import settings
from src.schemas.llm import LLMResponse
from src.utils.exceptions import ExternalServiceError

logger = logging.getLogger(__name__)


class GroqClient:
    """Thin async wrapper around Groq's chat-completions endpoint."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        transport: Transport | None = None,
    ) -> None:
        self.api_key = api_key or settings.GROQ_API_KEY
        self.model = model or settings.GROQ_MODEL
        self.timeout = timeout if timeout is not None else settings.GROQ_TIMEOUT_SECONDS
        self._transport = transport

    async def complete(self, messages: list[dict[str, Any]]) -> LLMResponse:
        """One chat completion; returns content plus token usage."""
        if not self.api_key:
            raise ExternalServiceError("GROQ_API_KEY is not configured")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": 4096,  # Prevent reasoning from consuming all tokens
        }
        started = time.perf_counter()
        body = await post_json(
            url=settings.GROQ_API_URL,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            payload=payload,
            timeout=self.timeout,
            transport=self._transport,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000

        choices = body.get("choices") or []
        message = (choices[0] or {}).get("message", {}) if choices else {}
        content = message.get("content")
        usage = body.get("usage") or {}
        input_tokens = usage.get("prompt_tokens")
        output_tokens = usage.get("completion_tokens")

        # Debug: log the full response structure to understand what Groq returned
        logger.debug(
            "Groq response body: choices_count=%d, message_keys=%s, content_type=%s",
            len(choices), list(message.keys()) if message else "empty", type(content).__name__
        )
        if not content:
            logger.warning(
                "Groq returned empty or null content. Full response: %s",
                body
            )

        result = LLMResponse(
            content=content if isinstance(content, str) or content is None else str(content),
            input_tokens=input_tokens if isinstance(input_tokens, int) else None,
            output_tokens=output_tokens if isinstance(output_tokens, int) else None,
            processing_time_ms=elapsed_ms,
        )
        logger.debug(
            "Groq completion done (model=%s, in=%s, out=%s tokens, %.0fms)",
            self.model, result.input_tokens, result.output_tokens, elapsed_ms,
        )
        return result
