"""Review workflow: human approval/rejection decision → continue or terminate (DESIGN §5.3)."""

from __future__ import annotations

import logging
from typing import Any, AsyncIterator, Optional

from src.config.constants import ProcessingStage, ApprovalStage
from src.repository import request_repository, document_repository
from src.schemas.client import ExtractedDocument
from src.schemas.records import RequestRecord, DocumentRecord
from src.services import processing_service, review_service, sse_service, approval_service as approval_service_module
from src.workflows.extraction_workflow import Dependencies

logger = logging.getLogger(__name__)

# Approval stages in order
_APPROVAL_STAGES = [
    ApprovalStage.VENDOR_VALIDATION,
    ApprovalStage.INVOICE_VALIDATION,
    ApprovalStage.ITEM_VALIDATION,
    ApprovalStage.TOTAL_AMOUNT_VALIDATION,
    ApprovalStage.TAX_VALIDATION,
]


async def review_workflow(
    *,
    request_id: str,
    processing_stage: Optional[str],
    review: str,
    reason: Optional[str],
    reason_id: Optional[str],
    deps: Optional[object] = None,
) -> AsyncIterator[str]:
    """Async SSE generator for the human-review path."""
    logger.info(
        "[REVIEW_WORKFLOW] Started — request_id=%s review=%s processing_stage=%s reason=%s",
        request_id, review, processing_stage, reason
    )
    record: Optional[RequestRecord] = None
    document: Optional[DocumentRecord] = None
    current_stage = "review_entry"
    try:
        logger.info(
            "[%s] REVIEW — received decision=%s stage=%s",
            request_id, review.upper(), processing_stage,
        )

        record = review_service.load_reviewable_request(request_id)
        document = document_repository.get_document_by_request(request_id)
        
        logger.info(
            "[%s] REVIEW — request and document loaded (status=%s current_stage=%s)",
            request_id, record.status, record.current_stage,
        )

        yield sse_service.stream_started(request_id).to_sse()
        yield sse_service.review_input_received(review, request_id).to_sse()
        yield sse_service.stage_started("review_entry", f"Processing {review} review...").to_sse()

        entry = review_service.record_review_decision(
            record, review=review, reason=reason, reason_id=reason_id
        )
        logger.info(
            "[%s] REVIEW — decision recorded (sequence=%d review=%s)",
            request_id, entry.review_sequence_number, review,
        )

        yield sse_service.review_stored(review, entry.review_sequence_number).to_sse()
        processing_service.stage_succeeded(
            document.document_id, request_id, "review_entry", f"review={review} stored"
        )
        yield sse_service.stage_completed(
            "review_entry", message=f"Review decision '{review}' recorded."
        ).to_sse()

        record = request_repository.get_request(request_id) or record

        if review == "rejected":
            # Human explicitly rejected — mark the failed stage as failed and terminate
            if processing_stage:
                processing_service.stage_failed(
                    document.document_id, request_id, processing_stage,
                    exc=Exception(f"rejected by human reviewer: {reason or 'no reason provided'}")
                )
            
            logger.warning(
                "[%s] REVIEW — REJECTED by human reviewer | stage=%s reason=%s reason_id=%s",
                request_id, processing_stage, reason, reason_id,
            )
            request_repository.update_request_state(
                request_id,
                status="rejected",
                final_decision="rejected",
                completed=True,
            )
            document_repository.update_document_state(
                document.document_id,
                rejection_reason=reason or "rejected by reviewer",
            )
            yield sse_service.decision_determined("rejected", reason or "rejected by reviewer").to_sse()
            yield sse_service.stream_completed(
                processing_service.final_summary(
                    record, "rejected", reason or "rejected by reviewer"
                )
            ).to_sse()
            return

        # Approved — mark the failed stage as completed
        if processing_stage:
            processing_service.stage_succeeded(
                document.document_id, request_id, processing_stage,
                message=f"approved by human reviewer"
            )
            logger.info(
                "[%s] REVIEW — marked stage '%s' as completed by human approval",
                request_id, processing_stage
            )
        
        # Determine what to do next based on the failed stage
        # Three scenarios:
        # 1. final_approval (final decision) → go to PO_UPDATE layer
        # 2. Other approval sub-stages → run remaining approval stages from next one
        # 3. Pre-approval stages → resume full pipeline from next stage
        
        extracted_doc = _reconstruct_document(document)
        logger.info(
            "[%s] REVIEW — document reconstructed (invoice_number=%s)",
            request_id, extracted_doc.invoice_number,
        )

        if processing_stage == "final_approval":
            # final_approval is the FINAL DECISION stage
            # After approval, skip directly to PO_UPDATE (next layer)
            logger.info(
                "[%s] REVIEW — final_approval approved by human, moving to PO_UPDATE layer",
                request_id
            )
            async for event in _run_po_update_layer(
                request_id=request_id,
                record=record,
                document_record=document,
                extracted_document=extracted_doc,
                deps=deps or Dependencies.default(),
            ):
                yield event
        
        elif _is_approval_sub_stage(processing_stage):
            # Other approval sub-stages (vendor_validation, item_validation, etc.)
            # Run remaining approval stages from the NEXT one
            logger.info(
                "[%s] REVIEW — approval sub-stage '%s' approved, running remaining approval stages",
                request_id, processing_stage
            )
            
            next_stage_name = _get_next_approval_stage_name(processing_stage)
            if next_stage_name:
                # There are more approval stages to run
                async for event in _run_remaining_approval_stages(
                    starting_stage_name=next_stage_name,
                    request_id=request_id,
                    record=record,
                    document_record=document,
                    extracted_document=extracted_doc,
                    deps=deps or Dependencies.default(),
                ):
                    yield event
            else:
                # No more approval stages, go to PO_UPDATE
                logger.info("[%s] REVIEW — no more approval stages, moving to PO_UPDATE", request_id)
                async for event in _run_po_update_layer(
                    request_id=request_id,
                    record=record,
                    document_record=document,
                    extracted_document=extracted_doc,
                    deps=deps or Dependencies.default(),
                ):
                    yield event
        
        else:
            # Pre-approval stages (extraction, confidence_score_check, etc.)
            # Resume the full pipeline from the NEXT stage in the main sequence
            logger.info(
                "[%s] REVIEW — pre-approval stage '%s' approved, resuming pipeline from next stage",
                request_id, processing_stage
            )
            resume_stage = _get_next_pipeline_stage(processing_stage)
            
            from src.workflows.extraction_workflow import _pipeline_from
            
            ctx = {
                "record": record,
                "document": document,
                "document_obj": extracted_doc,
                "deps": deps or Dependencies.default(),
            }
            async for event in _pipeline_from(ctx, resume_stage):
                yield event

    except Exception as exc:  # noqa: BLE001
        logger.exception("[%s] REVIEW — workflow failed", request_id)
        if record is not None and document is not None:
            processing_service.stage_failed(document.document_id, record.request_id, current_stage, exc)
        processing_service.mark_failure(record.request_id if record else "", exc, current_stage)
        yield sse_service.unable_to_process(
            message="Internal server error. Please try again later."
        ).to_sse()


async def _run_po_update_layer(
    *,
    request_id: str,
    record: RequestRecord,
    document_record: DocumentRecord,
    extracted_document: ExtractedDocument,
    deps: Any,
) -> AsyncIterator[str]:
    """Run PO_UPDATE stage (last stage after approval completes)."""
    from src.repository import processing_stage_repository
    
    approval: approval_service_module.ApprovalService = deps.approval_service
    document = extracted_document
    
    # Retrieve all critical data from final_approval stage's input metadata
    vendor_id = None
    matched_items = []
    po_number = None
    invoice_number = None
    
    all_stages = processing_stage_repository.get_stages_for_request(request_id)
    for stage in all_stages:
        if stage.stage_name == "final_approval" and stage.metadata:
            input_data = stage.metadata.get("input", {})
            vendor_id = input_data.get("vendor_id") or vendor_id
            matched_items = input_data.get("matched_items") or matched_items
            po_number = input_data.get("po_number") or po_number
            invoice_number = input_data.get("invoice_number") or invoice_number
            
            logger.info(
                "[%s] Retrieved from final_approval input: vendor_id=%s matched_items=%d po_number=%s invoice_number=%s",
                request_id, vendor_id, len(matched_items), po_number, invoice_number
            )
    
    logger.info(
        "[%s] PO_UPDATE — starting | vendor_id=%s po_number=%s invoice_number=%s",
        request_id, vendor_id, po_number, invoice_number
    )
    
    po_stage = ApprovalStage.PO_UPDATE.value
    yield sse_service.stage_started(po_stage, "Updating purchase order records...").to_sse()
    
    if vendor_id and po_number and invoice_number:
        po_result = approval.update_po(
            vendor_id=vendor_id,
            invoice_number=str(invoice_number),
            po_number=str(po_number),
            matched_items=matched_items,
        )
        logger.info(
            "[%s] PO_UPDATE — status=%s | new_balance=%s",
            request_id,
            po_result.get("status"),
            po_result.get("new_balance"),
        )
    else:
        logger.warning(
            "[%s] PO_UPDATE — skipped (missing vendor_id=%s, po_number=%s, or invoice_number=%s)",
            request_id, vendor_id, po_number, invoice_number,
        )
    
    processing_service.stage_succeeded(
        document_record.document_id, request_id, po_stage, "PO updated"
    )
    yield sse_service.stage_completed(po_stage, message="PO records updated.").to_sse()
    
    # Build and persist invoice record
    po_context = approval.po_context_for(document)
    invoice = approval.build_invoice_record(
        request=record,
        document=document,
        vendor_id=vendor_id or "",
        po_context=po_context,
        document_record=document_record,
    )
    approval.persist_invoice(invoice)
    logger.info(
        "[%s] INVOICE_PERSISTED — invoice_id=%s invoice_number=%s",
        request_id, invoice.invoice_id, invoice.invoice_number,
    )
    
    # Mark request as approved
    request_repository.update_request_state(
        request_id,
        status="approved",
        final_decision="approved",
        completed=True,
    )
    record = request_repository.get_request(request_id) or record
    
    logger.info("[%s] REVIEW — ✓ APPROVED (invoice processing complete)", request_id)
    yield sse_service.decision_determined("approved", "Invoice approved by human reviewer.").to_sse()
    yield sse_service.stream_completed(
        processing_service.final_summary(record, "approved", "Invoice approved by human reviewer")
    ).to_sse()


async def _run_remaining_approval_stages(
    *,
    starting_stage_name: str,
    request_id: str,
    record: RequestRecord,
    document_record: DocumentRecord,
    extracted_document: ExtractedDocument,
    deps: Any,
) -> AsyncIterator[str]:
    """Run approval stages starting from a specific stage (skipping earlier ones that passed)."""
    from src.workflows.approval_workflow import run_approval_stages_from
    
    logger.info(
        "[%s] Running remaining approval stages from '%s'",
        request_id, starting_stage_name
    )
    
    async for event in run_approval_stages_from(
        starting_stage_name=starting_stage_name,
        request_record=record,
        document_record=document_record,
        extracted_document=extracted_document,
        deps=deps,
        thresholds={},  # TODO: pass proper thresholds
        matched_items=None,
        vendor_id=None,
    ):
        yield event


def _is_approval_sub_stage(stage_name: Optional[str]) -> bool:
    """Check if a stage is part of APPROVAL_LAYER (not final_approval)."""
    approval_sub_stages = {
        "vendor_validation",
        "invoice_validation",
        "item_validation",
        "total_amount_validation",
        "tax_validation",
    }
    return stage_name in approval_sub_stages


def _get_next_approval_stage_name(current_stage: str) -> Optional[str]:
    """Get the next approval sub-stage name after the current one."""
    approval_sequence = [s.value for s in _APPROVAL_STAGES]
    
    try:
        current_index = approval_sequence.index(current_stage)
        if current_index + 1 < len(approval_sequence):
            return approval_sequence[current_index + 1]
    except ValueError:
        pass
    
    return None


def _get_next_pipeline_stage(failed_stage_name: Optional[str]) -> ProcessingStage:
    """Get the next stage in the main pipeline for pre-approval stages."""
    next_stage_map = {
        "extraction": ProcessingStage.CONFIDENCE_SCORE_CHECK,
        "confidence_score_check": ProcessingStage.EXTRACTION_COVERAGE_CHECK,
        "extraction_coverage_check": ProcessingStage.REQUIRED_FIELDS_CHECK,
        "required_fields_check": ProcessingStage.DEDUCTION_SERVICE_CALL,
        "deduction_service_call": ProcessingStage.APPROVAL_LAYER,
    }
    
    stage = next_stage_map.get(failed_stage_name, ProcessingStage.APPROVAL_LAYER)
    logger.info("[%s] Next pipeline stage after '%s' is %s", failed_stage_name, failed_stage_name, stage.value)
    return stage


def _reconstruct_document(doc_record: DocumentRecord) -> ExtractedDocument:
    """Rebuild the ExtractedDocument from persisted extracted_fields."""
    fields = doc_record.extracted_fields or {}
    try:
        return ExtractedDocument.model_validate(fields)
    except Exception:  # noqa: BLE001
        return ExtractedDocument()
