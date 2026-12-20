"""POST /processing_invoice — SSE streaming endpoint for all three workflow types."""

from __future__ import annotations

import logging
from typing import AsyncIterator, Optional

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import StreamingResponse

from src.config import settings
from src.config.constants import SourceType
from src.repository import request_repository
from src.repository.request_repository import generate_request_id
from src.services.invoice_service import InvoiceService
from src.utils.exceptions import InvalidFileError
from src.utils.validators import validate_form, validate_duplicate_invoice
from src.workflows.extraction_workflow import Dependencies, extraction_workflow
from src.workflows.retry_workflow import retry_workflow
from src.workflows.review_workflow import review_workflow

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Processing"])


@router.post(
    "/processing_invoice",
    summary="Process an invoice (extraction / retry / review)",
    description=(
        "Three-in-one SSE streaming endpoint. "
        "`source_type=invoice_extraction` starts a fresh extraction; "
        "`source_type=retry` resumes from the last checkpoint; "
        "`source_type=review` submits a human review decision."
    ),
    response_class=StreamingResponse,
)
async def process_invoice(
    source_type: str = Form(...),
    request_id: Optional[str] = Form(None),
    processing_stage: Optional[str] = Form(None),
    review: Optional[str] = Form(None),
    reason: Optional[str] = Form(None),
    reason_id: Optional[str] = Form(None),
    invoice: Optional[UploadFile] = File(None),
) -> StreamingResponse:
    """Validate inputs (HTTP errors here), then delegate to the appropriate async generator."""
    logger.info(
        "[API] POST /processing_invoice — source_type=%s request_id=%s review=%s processing_stage=%s",
        source_type, request_id, review, processing_stage
    )
    source = validate_form(
        source_type=source_type,
        request_id=request_id,
        review=review,
        reason=reason,
        reason_id=reason_id,
        has_invoice_file=invoice is not None,
    )

    deps = Dependencies.default()

    # --- HTTP INPUT_VALIDATION Layer (before streaming) ---
    # For INVOICE_EXTRACTION, perform validation and create request_id
    if source is SourceType.INVOICE_EXTRACTION:
        assert invoice is not None  # validated above
        from src.utils.checksum import sha256_bytes
        from src.repository import document_repository
        
        # Read file and calculate checksum
        file_bytes = await invoice.read()
        checksum = sha256_bytes(file_bytes)
        
        # Generate request_id if not provided
        rid = request_id or generate_request_id()
        
        # INPUT_VALIDATION: Check for duplicate checksum in documents
        duplicate_doc = document_repository.find_by_checksum(checksum)
        if duplicate_doc is not None:
            # Store failed request
            request_repository.create_request(
                request_id=rid,
                source_type="invoice_extraction",
                status="rejected",
            )
            # Update with failure details
            request_repository.update_request_state(
                rid,
                status="rejected",
                final_decision="rejected",
                completed=True,
            )
            # Update document with rejection reason
            document_repository.update_document_state(
                duplicate_doc.document_id,
                rejection_reason=f"Duplicate file - same checksum as {duplicate_doc.request_id}",
            )
            # Return HTTP 400 error
            raise InvalidFileError(
                f"Duplicate file detected. This file was already processed in request {duplicate_doc.request_id}"
            )
        
        # Validation passed - reset file pointer for streaming
        invoice.file.seek(0)

    async def _generate() -> AsyncIterator[str]:
        if source is SourceType.INVOICE_EXTRACTION:
            assert invoice is not None  # validated above
            file_bytes = await invoice.read()
            content_type = invoice.content_type or "application/pdf"
            file_size = len(file_bytes)
            InvoiceService().validate_file(
                content_type=content_type, size_bytes=file_size
            )
            rid = request_id or generate_request_id()
            async for event in extraction_workflow(
                file_bytes=file_bytes,
                filename=invoice.filename or "invoice.pdf",
                content_type=content_type,
                request_id=rid,
                dependencies=deps,
            ):
                yield event

        elif source is SourceType.RETRY:
            async for event in retry_workflow(
                request_id=str(request_id), deps=deps
            ):
                yield event

        else:  # REVIEW
            async for event in review_workflow(
                request_id=str(request_id),
                processing_stage=processing_stage,
                review=str(review),
                reason=reason,
                reason_id=reason_id,
                deps=deps,
            ):
                yield event

    return StreamingResponse(
        content=_generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
