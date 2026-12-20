"""LLM response DTOs returned by the Groq/LlamaParse clients."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class LLMResponse:
    """Structured response from a single LLM invocation."""

    content: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    processing_time_ms: float | None = None
