"""Human review intake: validation plus immutable review recording."""

from __future__ import annotations

import logging
from typing import Optional

from src.repository import request_repository, document_repository, review_repository
from src.schemas.records import RequestRecord, ReviewRecord
from src.utils.datetime_utils import utcnow
from src.utils.exceptions import InvalidReviewStatusError, RequestNotFoundError
from src.utils.validators import validate_rejection_details

logger = logging.getLogger(__name__)


def load_reviewable_request(request_id: str) -> RequestRecord:
    record = request_repository.get_request(request_id)
    if record is None:
        raise RequestNotFoundError(f"request '{request_id}' not found")
    if record.status != "pending_review":
        raise InvalidReviewStatusError(
            f"request '{request_id}' is in status '{record.status}'; "
            "review decisions are only accepted while status is 'pending_review'"
        )
    return record


def record_review_decision(
    record: RequestRecord,
    *,
    review: str,
    reason: Optional[str],
    reason_id: Optional[str] = None,
) -> ReviewRecord:
    if review == "rejected":
        validate_rejection_details(reason)
    
    # Update the existing pending review instead of creating a new one
    entry = review_repository.update_review(
        request_id=record.request_id,
        processing_stage=record.current_stage,
        review=review,
        remarks=reason,
        reason_id=reason_id,
    )
    
    if review == "approved":
        record.status = "processing"
        request_repository.update_request(record)
    else:  # rejected
        record.status = "rejected"
        record.final_decision = "rejected"
        record.completed_at = utcnow()
        request_repository.update_request(record)
        
        # Store rejection reason in document
        document = document_repository.get_document_by_request(record.request_id)
        if document:
            document_repository.update_document_state(
                document.document_id,
                rejection_reason=reason or "rejected by reviewer",
            )
    
    return entry
