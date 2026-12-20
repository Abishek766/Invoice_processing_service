"""Retry workflow: resume from the recorded current_stage checkpoint (DESIGN §5.1)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import AsyncIterator, Optional

from src.config.constants import ProcessingStage
from src.repository import request_repository, document_repository
from src.schemas.client import ExtractedDocument
from src.schemas.records import RequestRecord, DocumentRecord
from src.services import processing_service, sse_service
from src.utils.exceptions import RequestNotFoundError

logger = logging.getLogger(__name__)


async def retry_workflow(
    *,
    request_id: str,
    deps: Optional[object] = None,
) -> AsyncIterator[str]:
    """Async SSE generator for the retry path."""
    record: Optional[RequestRecord] = None
    document: Optional[DocumentRecord] = None
    current_stage = "retry_entry"
    try:
        logger.info(
            "[%s] RETRY — loading request and document",
            request_id,
        )
        record = request_repository.get_request(request_id)
        if record is None:
            raise RequestNotFoundError(f"request '{request_id}' not found")
        
        document = document_repository.get_document_by_request(request_id)
        if document is None:
            raise RequestNotFoundError(f"document for request '{request_id}' not found")

        logger.info(
            "[%s] RETRY — loaded (status=%s)",
            request_id, record.status,
        )

        yield sse_service.stream_started(request_id).to_sse()
        yield sse_service.stage_started(
            "retry_entry",
            f"Checking last failed stage for request '{request_id}'...",
        ).to_sse()

        # Reset status so pipeline gates pass
        request_repository.update_request_state(request_id, status="processing")
        record = request_repository.get_request(request_id) or record

        stage = _resume_stage(record)
        current_stage = stage.value

        logger.info("[%s] RETRY — resume point resolved to %s", request_id, current_stage.upper())
        processing_service.stage_succeeded(
            document.document_id, request_id, "retry_entry", f"resuming from {current_stage}"
        )
        yield sse_service.stage_completed(
            "retry_entry", message=f"Resuming from {current_stage}."
        ).to_sse()

        extracted_doc = _reconstruct_document(document)
        logger.info(
            "[%s] RETRY — document reconstructed (invoice_number=%s, fields=%d)",
            request_id, extracted_doc.invoice_number, len(document.extracted_fields or {}),
        )

        from src.workflows.extraction_workflow import Dependencies, _pipeline_from

        ctx = {
            "record": record,
            "document": document,
            "document_obj": extracted_doc,
            "deps": deps or Dependencies.default(),
        }
        async for event in _pipeline_from(ctx, stage):
            yield event

    except Exception as exc:  # noqa: BLE001
        logger.exception("[%s] RETRY — workflow failed", request_id)
        if record is not None and document is not None:
            processing_service.stage_failed(document.document_id, record.request_id, current_stage, exc)
        processing_service.mark_failure(record.request_id if record else "", exc, current_stage)
        yield sse_service.unable_to_process(
            message="Internal server error. Please try again later."
        ).to_sse()


def _resume_stage(record: RequestRecord) -> ProcessingStage:
    """Get the LAST FAILED stage from processing_stages table and resume from there.
    
    Flow:
    1. Query: WHERE request_id=?? AND status='failed' ORDER BY created_at DESC LIMIT 1
    2. Get the most recent failed stage
    3. Map stage name to ProcessingStage enum
    4. Return the stage to resume from
    """
    from src.repository import processing_stage_repository
    
    # Get the last failed stage using optimized query
    last_failed_stage = processing_stage_repository.get_last_failed_stage(record.request_id)
    
    if not last_failed_stage:
        # No failed stage found, default to EXTRACTION
        logger.info("[%s] No failed stage found, defaulting to EXTRACTION", record.request_id)
        return ProcessingStage.EXTRACTION
    
    stage_name = last_failed_stage.stage_name
    
    # Map stage name to ProcessingStage enum
    # Approval sub-stages all map to APPROVAL_LAYER - pipeline will handle them
    stage_map = {
        "extraction": ProcessingStage.EXTRACTION,
        "confidence_score_check": ProcessingStage.CONFIDENCE_SCORE_CHECK,
        "extraction_coverage_check": ProcessingStage.EXTRACTION_COVERAGE_CHECK,
        "required_fields_check": ProcessingStage.REQUIRED_FIELDS_CHECK,
        "deduction_service_call": ProcessingStage.DEDUCTION_SERVICE_CALL,
        "approval_layer": ProcessingStage.APPROVAL_LAYER,
        # Approval sub-stages map to APPROVAL_LAYER
        "vendor_validation": ProcessingStage.APPROVAL_LAYER,
        "invoice_validation": ProcessingStage.APPROVAL_LAYER,
        "item_validation": ProcessingStage.APPROVAL_LAYER,
        "total_amount_validation": ProcessingStage.APPROVAL_LAYER,
        "tax_validation": ProcessingStage.APPROVAL_LAYER,
        "final_approval": ProcessingStage.APPROVAL_LAYER,
        "po_update": ProcessingStage.APPROVAL_LAYER,
    }
    
    stage = stage_map.get(stage_name, ProcessingStage.EXTRACTION)
    logger.info("[%s] Last FAILED stage: %s (attempt=%d, created_at=%s) → resuming from %s", 
                record.request_id, stage_name, last_failed_stage.attempt_number, 
                last_failed_stage.created_at, stage.value)
    return stage


def _reconstruct_document(doc_record: DocumentRecord) -> ExtractedDocument:
    """Rebuild the ExtractedDocument from persisted extracted_fields."""
    fields = doc_record.extracted_fields or {}
    try:
        return ExtractedDocument.model_validate(fields)
    except Exception:  # noqa: BLE001
        return ExtractedDocument(**{k: v for k, v in fields.items() if hasattr(ExtractedDocument, k)})
