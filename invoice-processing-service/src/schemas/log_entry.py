"""LLM and error log entries appended to data/llm_logs.json and data/error_logs.json."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class LLMLogEntry(BaseModel):
    log_id: str
    request_id: str
    service_name: str                      # "llamaparse" | "groq" | "deduction_service"
    model_name: str
    processing_stage: str
    input_tokens: int | None = None        # None when the call fails before a response
    output_tokens: int | None = None
    processing_time: float                  # milliseconds
    created_at: datetime


class ErrorLogEntry(BaseModel):
    error_id: str
    request_id: str
    processing_stage: str | None = None
    error_type: str
    error_message: str
    stack_trace: str | None = None
    created_at: datetime
