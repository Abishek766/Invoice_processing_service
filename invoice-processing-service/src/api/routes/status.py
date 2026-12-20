"""Processing status endpoints.

GET /get_processing_invoice — retrieve dashboard statistics and recent invoices (with pagination)
GET /get_processing_invoice/{request_id} — retrieve detailed processing status for a specific request
"""

from __future__ import annotations

import logging
from typing import Optional, Any

from fastapi import APIRouter, Query, Path
from pydantic import BaseModel

from src.repository import request_repository, document_repository, processing_stage_repository, review_repository
from src.schemas.response import (
    ProcessingDetailsResponse,
    ProcessingStageResponse,
    ReviewHistoryItem,
)
from src.utils.exceptions import RequestNotFoundError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Processing"])


class DashboardStatsResponse(BaseModel):
    stats: dict[str, int]
    recent_invoices: list[dict[str, Any]]


@router.get(
    "/get_processing_invoice",
    summary="Retrieve dashboard statistics and recent invoices",
    response_model=DashboardStatsResponse,
    response_model_exclude_none=True,
)
def get_dashboard_stats(
    limit: int = Query(50, description="Number of recent invoices to return"),
    offset: int = Query(0, description="Offset for pagination"),
):
    """
    Get dashboard statistics and paginated list of recent invoices.
    
    Returns:
    - stats: Aggregated counts (total, pending_review, successfully_processed, failed)
    - recent_invoices: Paginated list of recent requests sorted by creation date
    """
    all_requests = request_repository.get_all_requests()
    
    # Calculate stats
    total_invoices = len(all_requests)
    pending_review_count = sum(1 for r in all_requests if r.status == "pending_review")
    successfully_processed_count = sum(1 for r in all_requests if r.status == "approved")
    failed_count = sum(1 for r in all_requests if r.status == "rejected")
    
    stats = {
        "total_invoices": total_invoices,
        "pending_review_count": pending_review_count,
        "successfully_processed_count": successfully_processed_count,
        "failed_count": failed_count,
    }
    
    # Get recent invoices with pagination
    recent_requests = sorted(all_requests, key=lambda r: r.created_at or "", reverse=True)[offset:offset+limit]
    
    recent_invoices = []
    for req in recent_requests:
        doc = document_repository.get_document_by_request(req.request_id)
        recent_invoices.append({
            "request_id": req.request_id,
            "document_name": doc.file_path.split("\\")[-1] if doc and doc.file_path else "unknown",
            "status": req.status,
            "created_at": req.created_at.isoformat() if req.created_at else None,
        })
    
    return DashboardStatsResponse(
        stats=stats,
        recent_invoices=recent_invoices,
    )


@router.get(
    "/get_processing_invoice/{request_id}",
    summary="Retrieve detailed processing status for a specific request",
    response_model=ProcessingDetailsResponse,
    response_model_exclude_none=True,
)
def get_processing_invoice_detail(
    request_id: str = Path(..., description="Processing request ID"),
):
    """
    Get detailed processing information for a specific request.
    
    Returns:
    - Full request details including extracted fields, processing stages, and review history
    
    Raises:
    - 404: Request not found
    """
    record = request_repository.get_request(request_id)
    if record is None:
        raise RequestNotFoundError(f"request '{request_id}' not found")
    
    # Get document record (if exists)
    document = document_repository.get_document_by_request(request_id)

    # Stage history from processing_stages table (not embedded in request)
    stage_records = processing_stage_repository.get_stages_for_request(request_id) if document else []
    stages: Optional[list[ProcessingStageResponse]] = (
        [
            ProcessingStageResponse(
                stage_name=entry.stage_name,
                status=entry.status,
                message=entry.metadata.get("message") if entry.metadata else None,
                attempt_number=entry.attempt_number,
                started_at=entry.started_at or None,
                completed_at=entry.completed_at or None,
                duration_seconds=entry.duration_seconds or None,
                error_type=entry.metadata.get("error_type") if entry.metadata else None,
                error_message=entry.metadata.get("error_message") if entry.metadata else None,
            )
            for entry in stage_records
        ]
        if stage_records
        else None
    )

    # Review history — omit the key entirely when no reviews recorded yet
    raw_reviews = review_repository.reviews_for_request(request_id)
    reviews: Optional[list[ReviewHistoryItem]] = (
        [
            ReviewHistoryItem(
                review_id=entry.review_id,
                review_decision=entry.review,
                failed_stage_name=entry.failed_stage_name,
                reason=entry.remarks or None,
                reason_id=entry.reason_id or None,
                processing_stage=entry.processing_stage or None,
                review_sequence_number=entry.review_sequence_number,
                reviewed_at=entry.reviewed_at or None,
            )
            for entry in raw_reviews
        ]
        if raw_reviews
        else None
    )

    # extracted_fields and rejection_reason from document record
    extracted = document.extracted_fields if document and document.extracted_fields else None
    rejection_reason = document.rejection_reason if document else None
    deduction_status = document.deduction_status if document else None
    deduction_response = document.deduction_response if document else None
    
    # Extract review_reason from deduction response remarks if decision is human_review
    review_reason = None
    if record.final_decision == "human_review" and deduction_response and deduction_response.get("remarks"):
        review_reason = deduction_response.get("remarks")

    return ProcessingDetailsResponse(
        request_id=record.request_id,
        source_type=record.source_type,
        status=record.status,
        created_at=record.created_at or None,
        updated_at=record.updated_at or None,
        processing_stage=record.current_stage or None,
        stages=stages,
        extracted_fields=extracted,
        deduction_response=deduction_response,
        deduction_status=deduction_status or None,
        decision=record.final_decision or None,
        review_reason=review_reason,
        rejection_reason=rejection_reason or None,
        rejection_reason_id=None,
        review_history=reviews,
    )
