"""SSE event factories — build typed events for the workflow generators."""

from __future__ import annotations

from typing import Any, Optional

from src.utils.sse import SSEEvent, SSEEventType, sse


def stream_started(request_id: str) -> SSEEvent:
    return sse(SSEEventType.STREAM_STARTED, data={"request_id": request_id},
               message="Invoice processing started")


def stage_started(stage: str, message: Optional[str] = None) -> SSEEvent:
    return sse(SSEEventType.STAGE_STARTED, stage=stage,
               message=message or f"Stage {stage} started")


def stage_completed(
    stage: str, *, status: str = "completed", message: Optional[str] = None,
    decision: Optional[str] = None,
) -> SSEEvent:
    return sse(
        SSEEventType.STAGE_COMPLETED, stage=stage, status=status,
        message=message, decision=decision,
    )


def extraction_complete(field_count: int) -> SSEEvent:
    return sse(SSEEventType.EXTRACTION_COMPLETE,
               data={"extracted_field_count": field_count})


def missing_fields_detected(fields: list[str], scenario: str) -> SSEEvent:
    return sse(SSEEventType.MISSING_FIELDS_DETECTED,
               data={"fields": fields, "scenario": scenario})


def deduction_called(missing_fields: list[str]) -> SSEEvent:
    return sse(SSEEventType.DEDUCTION_CALLED,
               data={"missing_fields": missing_fields},
               message="Invoking Deduction Service")


def deduction_response(decision: Optional[str], detected: list[str], unresolved: list[str], remarks: Optional[str] = None) -> SSEEvent:
    return sse(SSEEventType.DEDUCTION_RESPONSE,
               data={"decision": decision, "detected": detected, "unresolved": unresolved, "remarks": remarks})


def validation_complete(stage: str, outcome: str, details: str) -> SSEEvent:
    return sse(SSEEventType.VALIDATION_COMPLETE, stage=stage,
               data={"outcome": outcome, "details": details})


def decision_determined(decision: str, reason: Optional[str] = None) -> SSEEvent:
    return sse(SSEEventType.DECISION_DETERMINED, decision=decision, message=reason)


def review_input_received(review: str, request_id: str) -> SSEEvent:
    return sse(SSEEventType.REVIEW_INPUT_RECEIVED,
               data={"request_id": request_id, "review": review})


def review_stored(review: str, sequence: int) -> SSEEvent:
    return sse(SSEEventType.REVIEW_STORED, data={"review": review, "sequence": sequence})


def stream_completed(summary: dict[str, Any]) -> SSEEvent:
    # Extract decision, status, and message from summary to put at top level for frontend access
    decision = summary.get("decision") or summary.get("final_decision")
    status = summary.get("status")
    message = summary.get("message") or summary.get("rejection_reason")
    return sse(SSEEventType.STREAM_COMPLETED, decision=decision, status=status, message=message, data=summary)


def stream_failed(message: str, error_type: Optional[str] = None) -> SSEEvent:
    return sse(SSEEventType.STREAM_FAILED, message=message,
               data={"error_type": error_type})


def unable_to_process(message: str = "Internal server error. Please try again later.") -> SSEEvent:
    """Send generic error message for 500-level server errors (LLM, syntax, config, etc.)."""
    return sse(SSEEventType.UNABLE_TO_PROCESS, message=message,
               data={"error_category": "server_error"})
