"""Approval Layer: seven-stage async SSE generator (DESIGN §5.2)."""

from __future__ import annotations

import logging
from typing import Any, AsyncIterator

from src.config.constants import ApprovalStage, ProcessingStage
from src.repository import request_repository, document_repository
from src.schemas.client import ExtractedDocument
from src.schemas.records import RequestRecord, DocumentRecord
from src.services import processing_service, sse_service, validation_service
from src.services.approval_service import ApprovalService

logger = logging.getLogger(__name__)

_APPROVAL_STAGES = [
    ApprovalStage.VENDOR_VALIDATION,
    ApprovalStage.INVOICE_VALIDATION,
    ApprovalStage.ITEM_VALIDATION,
    ApprovalStage.TOTAL_AMOUNT_VALIDATION,
    ApprovalStage.TAX_VALIDATION,
]


async def run_approval_layer(
    *,
    request_record: RequestRecord,
    document_record: DocumentRecord,
    extracted_document: ExtractedDocument,
    deps: Any,
    thresholds: Any,
) -> AsyncIterator[str]:
    """Seven-stage approval pipeline; yields SSE strings throughout."""
    approval: ApprovalService = deps.approval_service
    record = request_record
    document = extracted_document

    request_repository.update_request_state(
        record.request_id,
        current_stage=ProcessingStage.APPROVAL_LAYER.value,
        status="processing",
    )

    po_context = approval.po_context_for(document)
    stage_results = []
    matched_items: list[dict[str, Any]] = []
    vendor_id: str | None = None
    failed_stage_name: str | None = None  # Track the first stage that needs human review

    logger.info(
        "[%s] APPROVAL_LAYER — starting 7-stage validation | po_number=%s vendor=%s",
        record.request_id, document.po_number, document.vendor_name,
    )

    yield sse_service.stage_started(
        "approval_layer", "Running 7-stage approval validation..."
    ).to_sse()

    # ── Stages 1–5: sequential validation stages ───────────────────────────
    for stage_enum in _APPROVAL_STAGES:
        stage_name = stage_enum.value
        logger.info("[%s] %s — starting", record.request_id, stage_name.upper())
        yield sse_service.stage_started(stage_name).to_sse()

        result, matched, vendor_id = await approval.run_stage(
            stage_enum,
            document=document,
            po_context=po_context,
            thresholds=thresholds,
            matched_items=matched_items,
            vendor_id=vendor_id,
            request_id=record.request_id,
        )
        if matched:
            matched_items = matched

        # Mark stage based on outcome: "accept" = succeeded, else = failed
        if result.outcome == "accept":
            processing_service.stage_succeeded(
                document_record.document_id, record.request_id, stage_name, result.details
            )
        else:
            # Mark as failed for human_review and reject outcomes
            # This ensures retry can find the failed stage
            processing_service.stage_failed(
                document_record.document_id, record.request_id, stage_name,
                exc=Exception(f"Stage requires {result.outcome}: {result.details}")
            )
        
        # Store input/output metadata for each approval stage
        from src.repository import processing_stage_repository
        last_stage = processing_stage_repository.get_stages_for_request(record.request_id)
        if last_stage:
            most_recent_stage = last_stage[-1]  # Get the last one
            if most_recent_stage.stage_name == stage_name:
                metadata = dict(most_recent_stage.metadata or {})
                
                # Store INPUT
                input_data = {}
                if stage_name == "vendor_validation":
                    input_data = {"vendor_name": str(document.vendor_name or "")}
                elif stage_name == "invoice_validation":
                    input_data = {"invoice_number": str(document.invoice_number or ""), "due_date": str(document.due_date or "")}
                elif stage_name == "item_validation":
                    input_data = {"invoice_items_count": len(document.items or [])}
                elif stage_name == "total_amount_validation":
                    input_data = {"total_amount": str(document.total_amount or ""), "po_number": str(document.po_number or "")}
                elif stage_name == "tax_validation":
                    input_data = {"tax_amount": str(document.tax_amount or ""), "tax_rate": str(document.tax_rate or "")}
                
                metadata["input"] = input_data
                
                # Store OUTPUT
                output_data = {}
                if vendor_id:
                    output_data["vendor_id"] = vendor_id
                if matched_items:
                    output_data["matched_items"] = matched_items
                output_data["outcome"] = result.outcome
                output_data["details"] = result.details
                
                metadata["output"] = output_data
                
                processing_stage_repository.mark_stage_completed(
                    most_recent_stage.stage_id,
                    metadata=metadata
                ) if result.outcome == "accept" else processing_stage_repository.mark_stage_failed(
                    most_recent_stage.stage_id,
                    error_message=str(result.details),
                    metadata=metadata
                )
        
        stage_results.append(result)
        
        # Track the first stage that requests human review
        if result.outcome == "human_review" and failed_stage_name is None:
            failed_stage_name = stage_name

        if result.outcome == "accept":
            logger.info(
                "[%s] %s — PASSED | %s",
                record.request_id, stage_name.upper(), result.details,
            )
        elif result.outcome == "human_review":
            logger.warning(
                "[%s] %s — HUMAN_REVIEW | %s",
                record.request_id, stage_name.upper(), result.details,
            )
        else:
            logger.warning(
                "[%s] %s — REJECTED | %s",
                record.request_id, stage_name.upper(), result.details,
            )

        yield sse_service.validation_complete(stage_name, result.outcome, result.details).to_sse()
        yield sse_service.stage_completed(
            stage_name, decision=result.outcome, message=result.details
        ).to_sse()

    # ── Stage 6: final approval aggregation ────────────────────────────────
    final_stage = ApprovalStage.FINAL_APPROVAL.value
    logger.info("[%s] FINAL_APPROVAL — aggregating %d validation results", record.request_id, len(stage_results))
    yield sse_service.stage_started(final_stage, "Aggregating validation results...").to_sse()

    decision, reason = validation_service.final_approval(stage_results)
    processing_service.stage_succeeded(
        document_record.document_id, record.request_id, final_stage, decision
    )
    
    # Store final approval input/output with all critical data for review flow
    from src.repository import processing_stage_repository
    final_approval_stages = processing_stage_repository.get_stages_for_request(record.request_id)
    if final_approval_stages:
        most_recent_stage = final_approval_stages[-1]
        if most_recent_stage.stage_name == final_stage:
            metadata = dict(most_recent_stage.metadata or {})
            
            # Store INPUT: all critical data needed for PO_UPDATE
            metadata["input"] = {
                "po_number": str(document.po_number or ""),
                "invoice_number": str(document.invoice_number or ""),
                "vendor_id": vendor_id or "",
                "matched_items_count": len(matched_items or []),
                "matched_items": matched_items or [],
            }
            
            # Store OUTPUT
            metadata["output"] = {
                "decision": decision,
                "reason": reason,
            }
            
            processing_stage_repository.mark_stage_completed(
                most_recent_stage.stage_id,
                metadata=metadata
            )

    logger.info("[%s] FINAL_APPROVAL — decision=%s | %s", record.request_id, decision.upper(), reason)
    yield sse_service.stage_completed(final_stage, decision=decision, message=reason).to_sse()

    if decision == "rejected":
        logger.warning("[%s] APPROVAL_LAYER — REJECTED | %s", record.request_id, reason)
        request_repository.update_request_state(
            record.request_id,
            status="rejected",
            final_decision="rejected",
            completed=True,
        )
        document_repository.update_document_state(
            document_record.document_id,
            rejection_reason=reason,
        )
        record = request_repository.get_request(record.request_id) or record
        yield sse_service.decision_determined("rejected", reason).to_sse()
        yield sse_service.stream_completed(
            processing_service.final_summary(record, "rejected", reason)
        ).to_sse()
        return

    if decision == "human_review":
        logger.info("[%s] APPROVAL_LAYER — routed to HUMAN_REVIEW | %s", record.request_id, reason)
        request_repository.update_request_state(record.request_id, status="pending_review")
        record = request_repository.get_request(record.request_id) or record
        
        # Update or create review record
        from src.repository import review_repository
        review_repository.update_review(
            request_id=record.request_id,
            processing_stage=record.current_stage,
            review="pending",
            remarks=reason,
        )
        
        yield sse_service.decision_determined("human_review", reason).to_sse()
        yield sse_service.stream_completed(
            processing_service.final_summary(record, "human_review", reason)
        ).to_sse()
        return

    # ── Stage 7: PO update (approved-only, idempotent) ─────────────────────
    po_stage = ApprovalStage.PO_UPDATE.value
    logger.info(
        "[%s] PO_UPDATE — updating PO | vendor_id=%s po_number=%s invoice_number=%s",
        record.request_id, vendor_id, document.po_number, document.invoice_number,
    )
    yield sse_service.stage_started(po_stage, "Updating purchase order records...").to_sse()

    if vendor_id and document.po_number and document.invoice_number:
        po_result = approval.update_po(
            vendor_id=vendor_id,
            invoice_number=str(document.invoice_number),
            po_number=str(document.po_number),
            matched_items=matched_items,
        )
        logger.info(
            "[%s] PO_UPDATE — status=%s | new_balance=%s",
            record.request_id,
            po_result.get("status"),
            po_result.get("new_balance"),
        )
    else:
        logger.warning(
            "[%s] PO_UPDATE — skipped (missing vendor_id, po_number, or invoice_number)",
            record.request_id,
        )

    processing_service.stage_succeeded(
        document_record.document_id, record.request_id, po_stage, "PO updated"
    )
    yield sse_service.stage_completed(po_stage, message="PO records updated.").to_sse()

    # ── Persist invoice and mark approved ──────────────────────────────────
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
        record.request_id, invoice.invoice_id, invoice.invoice_number,
    )

    request_repository.update_request_state(
        record.request_id,
        status="approved",
        final_decision="approved",
        completed=True,
    )
    record = request_repository.get_request(record.request_id) or record

    logger.info("[%s] APPROVAL_LAYER — ✓ APPROVED", record.request_id)
    yield sse_service.decision_determined("approved", reason).to_sse()
    yield sse_service.stream_completed(
        processing_service.final_summary(record, "approved", reason)
    ).to_sse()


async def run_approval_stages_from(
    *,
    starting_stage_name: str,
    request_record: RequestRecord,
    document_record: DocumentRecord,
    extracted_document: ExtractedDocument,
    deps: Any,
    thresholds: Any,
    matched_items: list[dict[str, Any]] | None = None,
    vendor_id: str | None = None,
) -> AsyncIterator[str]:
    """Run approval stages starting from a specific stage (for user-approved reviews).
    
    When user approves a human review, skip the failed stage and run only
    the remaining stages in the approval pipeline.
    
    Args:
        starting_stage_name: Which stage to start from (e.g., "invoice_validation")
        matched_items: Pre-computed matched items from previous stages
        vendor_id: Pre-identified vendor_id from previous stages
    """
    approval: ApprovalService = deps.approval_service
    record = request_record
    document = extracted_document
    
    # Find the starting index in _APPROVAL_STAGES
    stage_names = [stage.value for stage in _APPROVAL_STAGES]
    try:
        start_index = stage_names.index(starting_stage_name)
    except ValueError:
        logger.warning(
            "[%s] Starting stage '%s' not found in approval stages; starting from beginning",
            record.request_id, starting_stage_name
        )
        start_index = 0
    
    po_context = approval.po_context_for(document)
    stage_results = []
    if matched_items is None:
        matched_items = []
    
    logger.info(
        "[%s] APPROVAL_LAYER (RESUMED) — running from stage %d/%d (%s)",
        record.request_id, start_index + 1, len(_APPROVAL_STAGES), starting_stage_name,
    )
    
    yield sse_service.stage_started(
        "approval_layer_resumed", f"Resuming approval from {starting_stage_name}..."
    ).to_sse()
    
    # Run remaining validation stages
    for i, stage_enum in enumerate(_APPROVAL_STAGES[start_index:], start=start_index):
        stage_name = stage_enum.value
        logger.info("[%s] %s — starting (resumed)", record.request_id, stage_name.upper())
        yield sse_service.stage_started(stage_name).to_sse()
        
        result, matched, vendor_id = await approval.run_stage(
            stage_enum,
            document=document,
            po_context=po_context,
            thresholds=thresholds,
            matched_items=matched_items,
            vendor_id=vendor_id,
            request_id=record.request_id,
        )
        if matched:
            matched_items = matched
        
        # Mark stage based on outcome: "accept" = succeeded, else = failed
        if result.outcome == "accept":
            processing_service.stage_succeeded(
                document_record.document_id, record.request_id, stage_name, result.details
            )
        else:
            processing_service.stage_failed(
                document_record.document_id, record.request_id, stage_name,
                exc=Exception(f"Stage requires {result.outcome}: {result.details}")
            )
        
        stage_results.append(result)
        
        if result.outcome == "accept":
            logger.info(
                "[%s] %s — PASSED | %s",
                record.request_id, stage_name.upper(), result.details,
            )
        elif result.outcome == "human_review":
            logger.warning(
                "[%s] %s — HUMAN_REVIEW (resumed) | %s",
                record.request_id, stage_name.upper(), result.details,
            )
        else:
            logger.warning(
                "[%s] %s — REJECTED (resumed) | %s",
                record.request_id, stage_name.upper(), result.details,
            )
        
        yield sse_service.validation_complete(stage_name, result.outcome, result.details).to_sse()
        yield sse_service.stage_completed(
            stage_name, decision=result.outcome, message=result.details
        ).to_sse()
        
        # If any stage rejects, stop here
        if result.outcome != "accept":
            logger.warning(
                "[%s] APPROVAL_LAYER (RESUMED) — stopped at %s with outcome=%s",
                record.request_id, stage_name, result.outcome,
            )
            if result.outcome == "human_review":
                # Route to human review again with the failing stage name
                request_repository.update_request_state(record.request_id, status="pending_review")
                from src.repository import review_repository
                review_repository.update_review(
                    request_id=record.request_id,
                    processing_stage=record.current_stage,
                    review="pending",
                    remarks=result.details,
                )
                yield sse_service.decision_determined("human_review", result.details).to_sse()
                yield sse_service.stream_completed(
                    processing_service.final_summary(record, "human_review", result.details)
                ).to_sse()
                return
            else:
                # Rejected
                request_repository.update_request_state(
                    record.request_id,
                    status="rejected",
                    final_decision="rejected",
                    completed=True,
                )
                document_repository.update_document_state(
                    document_record.document_id,
                    rejection_reason=result.details,
                )
                yield sse_service.decision_determined("rejected", result.details).to_sse()
                yield sse_service.stream_completed(
                    processing_service.final_summary(record, "rejected", result.details)
                ).to_sse()
                return
    
    # ── Final approval (after all remaining stages pass) ────────────────────
    final_stage = ApprovalStage.FINAL_APPROVAL.value
    logger.info(
        "[%s] FINAL_APPROVAL (RESUMED) — aggregating %d validation results",
        record.request_id, len(stage_results),
    )
    yield sse_service.stage_started(final_stage, "Aggregating validation results...").to_sse()
    
    decision, reason = validation_service.final_approval(stage_results)
    processing_service.stage_succeeded(
        document_record.document_id, record.request_id, final_stage, decision
    )
    
    logger.info("[%s] FINAL_APPROVAL (RESUMED) — decision=%s | %s", record.request_id, decision.upper(), reason)
    yield sse_service.stage_completed(final_stage, decision=decision, message=reason).to_sse()
    
    if decision == "rejected":
        logger.warning("[%s] APPROVAL_LAYER (RESUMED) — REJECTED | %s", record.request_id, reason)
        request_repository.update_request_state(
            record.request_id,
            status="rejected",
            final_decision="rejected",
            completed=True,
        )
        document_repository.update_document_state(
            document_record.document_id,
            rejection_reason=reason,
        )
        yield sse_service.decision_determined("rejected", reason).to_sse()
        yield sse_service.stream_completed(
            processing_service.final_summary(record, "rejected", reason)
        ).to_sse()
        return
    
    # Approved — proceed to PO update
    po_stage = ApprovalStage.PO_UPDATE.value
    logger.info("[%s] PO_UPDATE (RESUMED) — starting | vendor_id=%s po_number=%s", record.request_id, vendor_id, document.po_number)
    yield sse_service.stage_started(po_stage, "Updating purchase order records...").to_sse()
    
    request_repository.update_request_state(
        record.request_id,
        status="approved",
        final_decision="approved",
        completed=True,
    )
    document_repository.update_document_state(
        document_record.document_id,
        approval_status="approved",
    )
    
    if vendor_id and document.po_number and document.invoice_number:
        po_result = approval.update_po_records(
            vendor_id=vendor_id,
            invoice_number=str(document.invoice_number),
            po_number=str(document.po_number),
            matched_items=matched_items,
        )
        logger.info(
            "[%s] PO_UPDATE (RESUMED) — status=%s | new_balance=%s",
            record.request_id,
            po_result.get("status"),
            po_result.get("new_balance"),
        )
    else:
        logger.warning(
            "[%s] PO_UPDATE (RESUMED) — skipped (missing vendor_id, po_number, or invoice_number)",
            record.request_id,
        )
    
    processing_service.stage_succeeded(
        document_record.document_id, record.request_id, po_stage, "PO updated"
    )
    yield sse_service.stage_completed(po_stage, message="PO records updated.").to_sse()
    
    yield sse_service.decision_determined("approved", "Invoice approved after user review.").to_sse()
    yield sse_service.stream_completed(
        processing_service.final_summary(record, "approved", "Invoice approved after user review.")
    ).to_sse()
