"""Immutable, append-only review history."""

from __future__ import annotations

import logging
from typing import Any

from src.repository import file_lock, read_json_array, write_json_array
from src.schemas.records import ReviewRecord
from src.utils.datetime_utils import utcnow
from src.utils.id_generator import new_review_id

logger = logging.getLogger(__name__)

FILENAME = "reviews.json"


def _rows() -> list[dict[str, Any]]:
    return read_json_array(FILENAME)


def record_review(
    *,
    request_id: str,
    processing_stage: str | None,
    failed_stage_name: str | None = None,
    review: str = "pending",
    remarks: str | None = None,
    reason_id: str | None = None,
) -> ReviewRecord:
    existing = reviews_for_request(request_id)
    entry = ReviewRecord(
        review_id=new_review_id(),
        request_id=request_id,
        processing_stage=processing_stage,
        failed_stage_name=failed_stage_name,
        review_sequence_number=len(existing) + 1,
        review=review,
        remarks=remarks,
        reason_id=reason_id,
        reviewed_at=utcnow(),
    )
    with file_lock(FILENAME):
        rows = _rows()
        rows.append(entry.model_dump(mode="json"))
        write_json_array(FILENAME, rows)
    logger.info(
        "review stored: request=%s decision=%s sequence=%s failed_stage=%s",
        request_id, review, entry.review_sequence_number, failed_stage_name,
    )
    return entry


def update_review(
    *,
    request_id: str,
    processing_stage: str | None,
    review: str,
    remarks: str | None = None,
    reason_id: str | None = None,
) -> ReviewRecord:
    """Update the latest pending review for a request/stage combination."""
    logger.info(
        "[update_review] Updating review: request=%s stage=%s review=%s",
        request_id, processing_stage, review
    )
    
    with file_lock(FILENAME):
        rows = _rows()
        
        # Find the latest pending review for this request/stage
        matching_indices = [
            i for i, row in enumerate(rows)
            if row.get("request_id") == request_id 
            and row.get("processing_stage") == processing_stage
            and row.get("review") == "pending"
        ]
        
        logger.info(
            "[update_review] Found %d pending reviews for request=%s stage=%s",
            len(matching_indices), request_id, processing_stage
        )
        
        if not matching_indices:
            # No pending review found, create a new one
            logger.warning(
                "No pending review found for request=%s stage=%s; creating new one",
                request_id, processing_stage
            )
            existing = reviews_for_request(request_id)
            entry = ReviewRecord(
                review_id=new_review_id(),
                request_id=request_id,
                processing_stage=processing_stage,
                review_sequence_number=len(existing) + 1,
                review=review,
                remarks=remarks,
                reason_id=reason_id,
                reviewed_at=utcnow(),
            )
            rows.append(entry.model_dump(mode="json"))
        else:
            # Update the latest pending review
            idx = matching_indices[-1]  # Get the last matching one
            logger.info(
                "[update_review] Updating review at index %d: %s → %s",
                idx, rows[idx].get("review"), review
            )
            rows[idx]["review"] = review
            rows[idx]["remarks"] = remarks
            rows[idx]["reason_id"] = reason_id
            rows[idx]["reviewed_at"] = utcnow().isoformat()
            entry = ReviewRecord(**rows[idx])
        
        write_json_array(FILENAME, rows)
    
    logger.info(
        "review updated: request=%s stage=%s decision=%s entry=%s",
        request_id, processing_stage, review, entry.model_dump(mode="json"),
    )
    return entry


def reviews_for_request(request_id: str) -> list[ReviewRecord]:
    rows = [ReviewRecord(**row) for row in _rows() if row.get("request_id") == request_id]
    rows.sort(key=lambda item: item.review_sequence_number)
    return rows
