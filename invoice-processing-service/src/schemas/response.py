"""HTTP response schemas for the status endpoint and error payloads.

Design rule: every nullable field defaults to None and the route is configured
with response_model_exclude_none=True, so only fields that actually carry a
value appear in the JSON response. A pending request returns only its identity
and status; a rejected request adds rejection details; an approved request adds
the final decision. Callers never receive a pile of null-filled keys.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict


class _ExcludeNoneModel(BaseModel):
    """Base that omits None-valued fields from serialisation."""
    model_config = ConfigDict(populate_by_name=True)


class ProcessingStageResponse(_ExcludeNoneModel):
    stage_name: str
    status: str
    attempt_number: int = 1
    # only present when the stage has something to say
    message: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    # only present when the stage failed
    error_type: Optional[str] = None
    error_message: Optional[str] = None


class ReviewHistoryItem(_ExcludeNoneModel):
    review_id: str
    review_decision: str                        # approved | rejected
    review_sequence_number: int = 1
    processing_stage: Optional[str] = None
    failed_stage_name: Optional[str] = None     # The validation stage that failed
    reviewed_at: Optional[datetime] = None
    # only present when decision == rejected
    reason: Optional[str] = None
    reason_id: Optional[str] = None


class ProcessingDetailsResponse(_ExcludeNoneModel):
    # Always present
    request_id: str
    source_type: str
    status: str                                 # pending|processing|approved|rejected|human_review|failed
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    # Present once at least one stage has run
    processing_stage: Optional[str] = None     # current function-level checkpoint
    stages: Optional[List[ProcessingStageResponse]] = None  # full stage history; omitted when empty

    # Present once extraction has completed
    extracted_fields: Optional[Dict[str, Any]] = None

    # Present after the Deduction Service has been called
    deduction_response: Optional[Dict[str, Any]] = None    # full deduction service response with remarks
    deduction_status: Optional[str] = None     # completed|human_review|rejected

    # Present once a final outcome is determined
    decision: Optional[str] = None             # approved|rejected|human_review
    review_reason: Optional[str] = None        # reason why human_review was triggered (from remarks)

    # Present only when status == rejected
    rejection_reason: Optional[str] = None
    rejection_reason_id: Optional[str] = None

    # Present only when reviews have been recorded
    review_history: Optional[List[ReviewHistoryItem]] = None


class ErrorResponse(BaseModel):
    error: str
    message: str
    details: Optional[Dict[str, Any]] = None
