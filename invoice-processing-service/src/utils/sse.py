"""SSE event types and formatting (event: + data: lines per the SSE spec)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from src.utils.datetime_utils import utcnow


class SSEEventType(str, Enum):
    # Workflow progress
    STAGE_STARTED = "stage_started"
    STAGE_COMPLETED = "stage_completed"
    EXTRACTION_COMPLETE = "extraction_complete"
    MISSING_FIELDS_DETECTED = "missing_fields_detected"
    DEDUCTION_CALLED = "deduction_called"
    DEDUCTION_RESPONSE = "deduction_response"
    VALIDATION_COMPLETE = "validation_complete"
    DECISION_DETERMINED = "decision_determined"

    # Review workflow
    REVIEW_INPUT_RECEIVED = "review_input_received"
    REVIEW_STORED = "review_stored"

    # Stream lifecycle
    STREAM_STARTED = "stream_started"
    STREAM_COMPLETED = "stream_completed"
    STREAM_FAILED = "stream_failed"
    UNABLE_TO_PROCESS = "unable_to_process"  # 500-level server errors


class SSEEvent(BaseModel):
    event: SSEEventType
    stage: str | None = None
    status: str | None = None
    decision: str | None = None
    message: str | None = None
    data: dict[str, Any] | None = None
    timestamp: datetime = Field(default_factory=utcnow)

    def to_sse(self) -> str:
        """Format as one SSE-compliant message terminated by a blank line."""
        return f"event: {self.event.value}\ndata: {self.model_dump_json()}\n\n"


def sse(
    event: SSEEventType,
    *,
    stage: str | None = None,
    status: str | None = None,
    decision: str | None = None,
    message: str | None = None,
    data: dict[str, Any] | None = None,
) -> SSEEvent:
    return SSEEvent(
        event=event, stage=stage, status=status, decision=decision, message=message, data=data
    )
