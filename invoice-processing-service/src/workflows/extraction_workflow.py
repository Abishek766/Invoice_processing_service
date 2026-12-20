"""Extraction workflow: the fresh-invoice async SSE generator (DESIGN §5.1).

Single centralized error handler: any failure after the first event is persisted
and emitted as exactly one `stream_failed` event; the exception is never
re-raised (HTTP status is already committed to 200 once streaming begins).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Optional

from src.clients.deduction_client import DeductionClient
from src.clients.groq_client import GroqClient
from src.clients.llama_parse_client import LlamaParseClient
from src.config import settings
from src.config.constants import ProcessingStage
from src.repository import request_repository, document_repository
from src.schemas.client import AvailableContext, ExtractedDocument, VerifiedPOContext
from src.schemas.records import RequestRecord, DocumentRecord, VendorRecord
from src.services import approval_service as approval_service_module
from src.services import invoice_service as invoice_service_module
from src.services import processing_service, sse_service, validation_service
from src.services.approval_service import ApprovalService
from src.services.decision_service import apply_deduction_outcome
from src.services.invoice_service import InvoiceService
from src.utils.checksum import sha256_bytes

logger = logging.getLogger(__name__)


@dataclass
class Dependencies:
    """Collaborators injected into workflows (overridable in tests)."""

    invoice_service: InvoiceService = field(default_factory=InvoiceService)
    approval_service: ApprovalService = field(
        default_factory=lambda: ApprovalService(groq=GroqClient())
    )
    deduction_client: DeductionClient = field(default_factory=DeductionClient)

    @classmethod
    def default(cls) -> "Dependencies":
        return cls(
            invoice_service=InvoiceService(
                llama_parse=LlamaParseClient(), groq=GroqClient()
            ),
            approval_service=ApprovalService(groq=GroqClient()),
            deduction_client=DeductionClient(),
        )


def _thresholds():
    return settings.get_settings()


def _refresh(record: RequestRecord) -> RequestRecord:
    fresh = request_repository.get_request(record.request_id)
    return fresh if fresh is not None else record


def _finish_rejected(ctx: dict[str, Any], *, reason_id: str, reason: str) -> AsyncIterator[str]:
    record: RequestRecord = ctx["record"]
    document: DocumentRecord = ctx["document"]
    request_repository.update_request_state(
        record.request_id,
        status="rejected",
        final_decision="rejected",
        completed=True,
    )
    document_repository.update_document_state(
        document.document_id,
        rejection_reason=reason,
    )
    record = _refresh(record)
    ctx["record"] = record
    ctx["decision"] = "rejected"
    yield sse_service.decision_determined("rejected", reason).to_sse()
    yield sse_service.stream_completed(
        processing_service.final_summary(record, "rejected", reason)
    ).to_sse()


def _finish_review(ctx: dict[str, Any], *, reason: str) -> AsyncIterator[str]:
    record: RequestRecord = ctx["record"]
    request_repository.update_request_state(
        record.request_id, status="pending_review", completed=False
    )
    record = _refresh(record)
    ctx["record"] = record
    ctx["decision"] = "human_review"
    
    # Record the review initiation (before human action)
    # This creates an audit trail of "why it was sent for review"
    from src.repository import review_repository
    review_repository.record_review(
        request_id=record.request_id,
        processing_stage=record.current_stage,
        review="pending",  # Indicates waiting for human decision
        remarks=reason,     # Store the reason it was routed to review
        reason_id=None,
    )
    
    yield sse_service.decision_determined("human_review", reason).to_sse()
    yield sse_service.stream_completed(
        processing_service.final_summary(record, "human_review", reason)
    ).to_sse()


async def extraction_workflow(
    *,
    file_bytes: bytes,
    filename: str,
    content_type: str,
    request_id: str,
    dependencies: Optional[Dependencies] = None,
) -> AsyncIterator[str]:
    deps = dependencies or Dependencies.default()
    record: Optional[RequestRecord] = None
    document: Optional[DocumentRecord] = None
    current_stage = "input_validation"
    try:
        yield sse_service.stream_started(request_id).to_sse()

        # --- INPUT_VALIDATION Layer ---
        # Step 1: Calculate checksum
        checksum = sha256_bytes(file_bytes)
        logger.info("[%s] INPUT_VALIDATION — file=%s size=%d bytes checksum=%s",
                    request_id, filename, len(file_bytes), checksum[:12] + "...")
        
        # Create request record (metadata only)
        record = request_repository.create_request(
            request_id=request_id,
            source_type="invoice_extraction",
        )
        
        # Create document record (file data)
        document = document_repository.create_document(
            request_id=request_id,
            checksum=checksum,
            file_path="",  # will be updated after preprocessing
            file_name=filename,
        )
        
        yield sse_service.stage_started("input_validation", "Validating request and file...").to_sse()
        processing_service.stage_succeeded(
            document.document_id, request_id, "input_validation", "file validated; checksum recorded"
        )
        logger.info("[%s] INPUT_VALIDATION — passed", request_id)
        yield sse_service.stage_completed(
            "input_validation", message="File validated; checksum recorded."
        ).to_sse()

        # --- PREPROCESSING (store the canonical upload for retry/resume) ---
        current_stage = "preprocessing"
        logger.info("[%s] PREPROCESSING — storing document", request_id)
        yield sse_service.stage_started("preprocessing", "Storing document...").to_sse()
        stored = deps.invoice_service.save_upload(
            request_id=request_id, filename=filename, file_bytes=file_bytes
        )
        # Update document with file path
        document_repository.update_document_state(
            document.document_id,
        )
        document.file_path = str(stored)
        document_repository.update_document(document)
        processing_service.stage_succeeded(
            document.document_id, request_id, "preprocessing", f"document stored at {stored}"
        )
        logger.info("[%s] PREPROCESSING — stored at %s", request_id, stored)
        yield sse_service.stage_completed(
            "preprocessing", message="Document stored for processing."
        ).to_sse()

        # --- EXTRACTION ---
        current_stage = ProcessingStage.EXTRACTION.value
        logger.info("[%s] EXTRACTION — calling LlamaParse + Groq structuring", request_id)
        yield sse_service.stage_started(
            "extraction", "Calling LlamaParse and structuring fields..."
        ).to_sse()
        extracted_doc, llm_logs = await deps.invoice_service.extract(
            request_id=request_id,
            file_bytes=file_bytes,
            filename=filename,
            content_type=content_type,
        )
        for entry in llm_logs:
            processing_service.log_llm(
                request_id=request_id,
                processing_stage=ProcessingStage.EXTRACTION.value,
                service_name=str(entry["service_name"]),
                model_name=str(entry["model_name"]),
                input_tokens=entry.get("input_tokens"),
                output_tokens=entry.get("output_tokens"),
                processing_time_ms=entry.get("processing_time"),
            )
        # Store extracted fields in document
        extracted_data = extracted_doc.model_dump(mode="json")
        document_repository.update_document_state(
            document.document_id,
            extracted_fields=extracted_data,
        )
        document.extracted_fields = extracted_data
        # Update request current_stage
        request_repository.update_request_state(
            record.request_id,
            current_stage=ProcessingStage.EXTRACTION.value,
        )
        record = _refresh(record)
        processing_service.stage_succeeded(
            document.document_id, request_id, "extraction", f"{len(extracted_data)} fields extracted"
        )
        logger.info("[%s] EXTRACTION — completed, %d fields extracted", request_id, len(extracted_data))
        yield sse_service.extraction_complete(len(extracted_data)).to_sse()
        yield sse_service.stage_completed(
            "extraction", message=f"{len(extracted_data)} fields extracted."
        ).to_sse()

        ctx: dict[str, Any] = {
            "record": record,
            "document": document,
            "document_obj": extracted_doc,
            "deps": deps,
        }
        async for event in _pipeline_from(ctx, ProcessingStage.CONFIDENCE_SCORE_CHECK):
            yield event

    except Exception as exc:  # noqa: BLE001 — single centralized stream handler
        logger.exception("extraction workflow failed for %s", request_id)
        if record is not None and document is not None:
            processing_service.stage_failed(document.document_id, record.request_id, current_stage, exc)
        processing_service.mark_failure(record.request_id if record else "", exc, current_stage)
        yield sse_service.unable_to_process(
            message="Internal server error. Please try again later."
        ).to_sse()
        # Do NOT re-raise: the client already received unable_to_process.


async def _pipeline_from(ctx: dict[str, Any], start: ProcessingStage) -> AsyncIterator[str]:
    """Shared continuation: extraction (if retrying) → confidence gate → three-scenario routing → approval layer."""
    deps: Dependencies = ctx["deps"]
    record: RequestRecord = ctx["record"]
    document_record: DocumentRecord = ctx["document"]
    document: ExtractedDocument = ctx["document_obj"]
    thresholds = _thresholds()

    order = [
        ProcessingStage.EXTRACTION,
        ProcessingStage.CONFIDENCE_SCORE_CHECK,
        ProcessingStage.EXTRACTION_COVERAGE_CHECK,
        ProcessingStage.REQUIRED_FIELDS_CHECK,
        ProcessingStage.DEDUCTION_SERVICE_CALL,
        ProcessingStage.APPROVAL_LAYER,
    ]
    
    # Find the starting index safely
    try:
        start_index = order.index(start)
    except ValueError:
        # If start stage not in list, default to CONFIDENCE_SCORE_CHECK
        logger.warning("Start stage %s not in pipeline order, defaulting to CONFIDENCE_SCORE_CHECK", start)
        start_index = order.index(ProcessingStage.CONFIDENCE_SCORE_CHECK)
    
    pending = order[start_index:]

    # --- RE-EXTRACTION (for retry after extraction failure) ---
    if ProcessingStage.EXTRACTION in pending:
        stage = ProcessingStage.EXTRACTION.value
        logger.info("[%s] EXTRACTION RETRY — calling LlamaParse + Groq structuring", record.request_id)
        yield sse_service.stage_started(
            "extraction", "Calling LlamaParse and structuring fields..."
        ).to_sse()
        
        try:
            # Get the file from document
            file_path = Path(document_record.file_path)
            if not file_path.exists():
                raise FileNotFoundError(f"Document file not found: {file_path}")
            
            file_bytes = file_path.read_bytes()
            filename = document_record.file_name
            content_type = "application/pdf" if filename.lower().endswith(".pdf") else "image/jpeg"
            
            extracted_doc, llm_logs = await deps.invoice_service.extract(
                request_id=record.request_id,
                file_bytes=file_bytes,
                filename=filename,
                content_type=content_type,
            )
            for entry in llm_logs:
                processing_service.log_llm(
                    request_id=record.request_id,
                    processing_stage=ProcessingStage.EXTRACTION.value,
                    service_name=str(entry["service_name"]),
                    model_name=str(entry["model_name"]),
                    input_tokens=entry.get("input_tokens"),
                    output_tokens=entry.get("output_tokens"),
                    processing_time_ms=entry.get("processing_time"),
                )
            
            # Store extracted fields in document
            extracted_data = extracted_doc.model_dump(mode="json")
            document_repository.update_document_state(
                document_record.document_id,
                extracted_fields=extracted_data,
            )
            document = extracted_doc
            
            # Update request current_stage
            request_repository.update_request_state(
                record.request_id,
                current_stage=ProcessingStage.EXTRACTION.value,
            )
            record = _refresh(record)
            
            processing_service.stage_succeeded(
                document_record.document_id, record.request_id, "extraction", f"{len(extracted_data)} fields extracted"
            )
            logger.info("[%s] EXTRACTION RETRY — completed, %d fields extracted", record.request_id, len(extracted_data))
            yield sse_service.extraction_complete(len(extracted_data)).to_sse()
            yield sse_service.stage_completed(
                "extraction", message=f"{len(extracted_data)} fields extracted."
            ).to_sse()
        except Exception as exc:
            logger.exception("[%s] EXTRACTION RETRY — failed", record.request_id)
            processing_service.stage_failed(
                document_record.document_id, record.request_id, stage, exc
            )
            yield sse_service.unable_to_process(
                message="Internal server error. Please try again later."
            ).to_sse()
            return
        
        # Update context for next stages
        ctx["document_obj"] = document
        ctx["record"] = record

    # --- CONFIDENCE GATE ---
    # Check invoice_confidence_score (LLM quality assessment)
    assessment = validation_service.assess_required_fields(document)
    ctx["assessment"] = assessment
    if ProcessingStage.CONFIDENCE_SCORE_CHECK in pending:
        stage = ProcessingStage.CONFIDENCE_SCORE_CHECK.value
        logger.info("[%s] CONFIDENCE_SCORE_CHECK — invoice_confidence_score=%.1f%%",
                    record.request_id, (document.invoice_confidence_score or 0) * 100)
        yield sse_service.stage_started(stage, "Checking invoice confidence score...").to_sse()
        result = validation_service.confidence_score_check(document, thresholds)
        record = _refresh(record)
        
        if result.outcome == "reject":
            logger.warning("[%s] CONFIDENCE_SCORE_CHECK — REJECTED: %s",
                           record.request_id, result.details)
            request_repository.update_request_state(
                record.request_id, current_stage=stage
            )
            processing_service.stage_failed(
                document_record.document_id, record.request_id, stage, Exception(result.details)
            )
            record = _refresh(record)
            ctx["record"] = record
            for event in _finish_rejected(
                ctx, reason_id="invoice_confidence_below_threshold", reason=result.details
            ):
                yield event
            return
        
        elif result.outcome == "review":
            # Confidence score between thresholds → Request human review
            logger.warning("[%s] CONFIDENCE_SCORE_CHECK — REQUIRES REVIEW: %s",
                           record.request_id, result.details)
            request_repository.update_request_state(
                record.request_id, current_stage=stage, status="pending_review"
            )
            processing_service.stage_succeeded(
                document_record.document_id, record.request_id, stage, result.details
            )
            record = _refresh(record)
            ctx["record"] = record
            for event in _finish_review(
                ctx, reason=result.details
            ):
                yield event
            return
        
        # outcome == "accept" → Continue to next stage
        processing_service.stage_succeeded(
            document_record.document_id, record.request_id, stage, result.details
        )
        request_repository.update_request_state(record.request_id, current_stage=stage)
        record = _refresh(record)
        ctx["record"] = record
        logger.info("[%s] CONFIDENCE_SCORE_CHECK — passed", record.request_id)
        yield sse_service.stage_completed(stage, message=result.details).to_sse()

    # --- EXTRACTION COVERAGE CHECK ---
    # Check if we extracted enough required fields (% of required fields)
    if ProcessingStage.EXTRACTION_COVERAGE_CHECK in pending:
        stage = ProcessingStage.EXTRACTION_COVERAGE_CHECK.value
        logger.info("[%s] EXTRACTION_COVERAGE_CHECK — coverage=%.1f%%",
                    record.request_id, assessment.coverage * 100)
        yield sse_service.stage_started(stage, "Checking extraction coverage...").to_sse()
        result = validation_service.extraction_coverage_check(assessment, thresholds)
        record = _refresh(record)
        
        if result.outcome == "reject":
            logger.warning("[%s] EXTRACTION_COVERAGE_CHECK — REJECTED: %s",
                           record.request_id, result.details)
            request_repository.update_request_state(
                record.request_id, current_stage=stage
            )
            processing_service.stage_failed(
                document_record.document_id, record.request_id, stage, Exception(result.details)
            )
            record = _refresh(record)
            ctx["record"] = record
            for event in _finish_rejected(
                ctx, reason_id="extraction_coverage_below_threshold", reason=result.details
            ):
                yield event
            return
        
        processing_service.stage_succeeded(
            document_record.document_id, record.request_id, stage, result.details
        )
        request_repository.update_request_state(record.request_id, current_stage=stage)
        record = _refresh(record)
        ctx["record"] = record
        logger.info("[%s] EXTRACTION_COVERAGE_CHECK — passed", record.request_id)
        yield sse_service.stage_completed(stage, message=result.details).to_sse()

    # --- REQUIRED FIELDS CHECK (three scenarios) ---
    if ProcessingStage.REQUIRED_FIELDS_CHECK in pending:
        stage = ProcessingStage.REQUIRED_FIELDS_CHECK.value
        logger.info("[%s] REQUIRED_FIELDS_CHECK — scenario=%s missing=%s",
                    record.request_id, assessment.scenario, assessment.missing_fields)
        yield sse_service.stage_started(stage, "Classifying required fields...").to_sse()
        request_repository.update_request_state(record.request_id, current_stage=stage)
        if assessment.missing_fields:
            yield sse_service.missing_fields_detected(
                assessment.missing_fields, assessment.scenario
            ).to_sse()

        if assessment.scenario == "all_missing":
            processing_service.stage_succeeded(
                document_record.document_id, record.request_id, stage, "all required fields missing"
            )
            logger.warning("[%s] REQUIRED_FIELDS_CHECK — REJECTED: all required fields missing",
                           record.request_id)
            record = _refresh(record)
            ctx["record"] = record
            for event in _finish_rejected(
                ctx,
                reason_id="all_required_fields_missing",
                reason="All required fields are missing from the extracted invoice",
            ):
                yield event
            return

        prescreen = validation_service.prescreen(document, thresholds)
        ctx["prescreen"] = prescreen
        if prescreen.outcome == "reject":
            processing_service.stage_failed(
                document_record.document_id, record.request_id, stage, Exception(prescreen.details)
            )
            logger.warning("[%s] REQUIRED_FIELDS_CHECK — pre-screen REJECTED: %s",
                           record.request_id, prescreen.details)
            record = _refresh(record)
            ctx["record"] = record
            for event in _finish_rejected(
                ctx, reason_id="prescreen_rejected", reason=prescreen.details
            ):
                yield event
            return

        ctx["available_context"] = _build_available_context(prescreen)
        processing_service.stage_succeeded(
            document_record.document_id, record.request_id, stage, assessment.scenario
        )
        record = _refresh(record)
        ctx["record"] = record
        logger.info("[%s] REQUIRED_FIELDS_CHECK — passed (scenario=%s)",
                    record.request_id, assessment.scenario)
        yield sse_service.stage_completed(
            stage, message=f"scenario={assessment.scenario}"
        ).to_sse()

    # --- DEDUCTION SERVICE CALL (skipped when everything is present) ---
    needs_deduction = (
        ProcessingStage.DEDUCTION_SERVICE_CALL in pending
        and assessment.scenario != "all_present"
    )
    if needs_deduction:
        stage = ProcessingStage.DEDUCTION_SERVICE_CALL.value
        logger.info("[%s] DEDUCTION_SERVICE_CALL — calling deduction service, missing=%s",
                    record.request_id, assessment.missing_fields)
        yield sse_service.deduction_called(assessment.missing_fields).to_sse()
        yield sse_service.stage_started(stage, "Invoking Deduction Service...").to_sse()
        
        deduction_req = {
            "missing_fields": assessment.missing_fields,
            "available_context": (
                ctx.get("available_context").model_dump(mode="json")
                if ctx.get("available_context")
                else None
            ),
        }
        logger.info("[%s] Available context being sent to deduction: %s",
                    record.request_id,
                    "null" if deduction_req["available_context"] is None else f"vendor={deduction_req['available_context'].get('vendor') is not None}, po={deduction_req['available_context'].get('po_context') is not None}")
        document_repository.update_document_state(
            document_record.document_id,
            deduction_request=deduction_req,
        )
        document_record.deduction_request = deduction_req
        
        # Collect deduction service events to yield
        deduction_events: list[dict[str, Any]] = []
        
        # Callback to relay deduction service events to frontend
        def relay_deduction_event(event_data: dict[str, Any]) -> None:
            """Store deduction service SSE events for relay to frontend."""
            try:
                deduction_events.append(event_data)
                logger.debug(
                    "[%s] Deduction Service intermediate event collected: tool=%s, event=%s, message=%s",
                    record.request_id,
                    event_data.get("tool"),
                    event_data.get("event"),
                    event_data.get("message")
                )
            except Exception as e:
                logger.warning("[%s] Error collecting deduction event: %s", record.request_id, e)
        
        final = await deps.deduction_client.call(
            request_id=record.request_id,
            missing_fields=assessment.missing_fields,
            extracted_document=document,
            available_context=ctx.get("available_context"),
            event_callback=relay_deduction_event,
        )
        
        # Relay all collected deduction service events to frontend as nested stages
        logger.info(
            "[%s] Relaying %d deduction service events to frontend",
            record.request_id,
            len(deduction_events)
        )
        for idx, deduction_event in enumerate(deduction_events):
            try:
                # Use 'tool' field if available, otherwise fall back to 'stage'
                tool_or_stage = deduction_event.get('tool') or deduction_event.get('stage', 'processing')
                # For tool events, make each tool_started/tool_completed pair use same stage name
                # so they appear as one stage transitioning from processing → completed
                sub_stage_name = f"deduction_{tool_or_stage}"
                message = deduction_event.get("message") or f"Tool: {tool_or_stage}"
                
                logger.info(
                    "[%s] Relaying deduction event %d/%d: tool=%s, sub_stage_name=%s, message=%s",
                    record.request_id,
                    idx + 1,
                    len(deduction_events),
                    tool_or_stage,
                    sub_stage_name,
                    message
                )
                
                # For tool_started events, emit as stage_started
                # For tool_completed events, emit as stage_completed
                if deduction_event.get("event") == "tool_started":
                    yield sse_service.stage_started(
                        sub_stage_name,
                        message
                    ).to_sse()
                elif deduction_event.get("event") == "tool_completed":
                    yield sse_service.stage_completed(
                        sub_stage_name,
                        message=message
                    ).to_sse()
                else:
                    # For other event types, emit both started and completed
                    yield sse_service.stage_started(
                        sub_stage_name,
                        message
                    ).to_sse()
                    yield sse_service.stage_completed(
                        sub_stage_name,
                        message=message
                    ).to_sse()
            except Exception as e:
                logger.warning("[%s] Error relaying deduction event: %s", record.request_id, e)
        processing_service.log_llm(
            request_id=record.request_id,
            processing_stage=stage,
            service_name="deduction_service",
            model_name="deduction-service",
            input_tokens=None,
            output_tokens=None,
            processing_time_ms=None,
        )
        
        # Update document with deduction response
        document_repository.update_document_state(
            document_record.document_id,
            deduction_response=final.result.model_dump(mode="json") if final.result else None,
            deduction_status=final.decision,
        )
        
        # Apply deduction outcome to request
        record = apply_deduction_outcome(_refresh(record), final, document_record)
        detected = (
            list((final.result.detected_fields or {}).keys()) if final.result else []
        )
        unresolved = (
            [item.field_name for item in final.result.unresolved_fields]
            if final.result
            else []
        )
        remarks = final.result.remarks if final.result else None
        yield sse_service.deduction_response(
            final.decision, detected, unresolved, remarks=remarks
        ).to_sse()

        if final.decision == "rejected":
            processing_service.stage_succeeded(
                document_record.document_id, record.request_id, stage, "rejected"
            )
            logger.warning("[%s] DEDUCTION_SERVICE_CALL — REJECTED by deduction service",
                           record.request_id)
            record = _refresh(record)
            ctx["record"] = record
            for event in _finish_rejected(
                ctx,
                reason_id="deduction_rejected",
                reason="Rejected by Deduction Service",
            ):
                yield event
            return
        if final.decision == "human_review":
            processing_service.stage_succeeded(
                document_record.document_id, record.request_id, stage, "human_review"
            )
            logger.info("[%s] DEDUCTION_SERVICE_CALL — routed to HUMAN_REVIEW",
                        record.request_id)
            record = _refresh(record)
            ctx["record"] = record
            # Use deduction service remarks as the reason for human review
            reason = final.result.remarks if final.result else "Deduction Service routed the invoice to human review"
            for event in _finish_review(ctx, reason=reason):
                yield event
            return
        
        # completed → merge fields and fall through to the approval layer.
        # Refresh document_record from repository to get merged fields
        document_record = document_repository.get_document_by_request(record.request_id)
        document = ExtractedDocument.model_validate(document_record.extracted_fields)
        ctx["document_obj"] = document
        processing_service.stage_succeeded(
            document_record.document_id, record.request_id, stage, "completed"
        )
        logger.info("[%s] DEDUCTION_SERVICE_CALL — completed, detected=%s",
                    record.request_id, list((final.result.detected_fields or {}).keys()) if final.result else [])
        yield sse_service.stage_completed(stage, message="Deduction completed.").to_sse()
    elif ProcessingStage.DEDUCTION_SERVICE_CALL in pending:
        processing_service.stage_succeeded(
            document_record.document_id,
            record.request_id,
            ProcessingStage.DEDUCTION_SERVICE_CALL.value,
            "skipped: all required fields present",
        )
        logger.info("[%s] DEDUCTION_SERVICE_CALL — skipped (all required fields present)",
                    record.request_id)
        yield sse_service.stage_completed(
            ProcessingStage.DEDUCTION_SERVICE_CALL.value,
            status="skipped",
            message="All required fields present; Deduction Service skipped.",
        ).to_sse()

    # --- APPROVAL LAYER ---
    if ProcessingStage.APPROVAL_LAYER in pending:
        from src.workflows.approval_workflow import run_approval_layer

        async for event in run_approval_layer(
            request_record=record,
            document_record=document_record,
            extracted_document=document,
            deps=deps,
            thresholds=thresholds,
        ):
            yield event
        return

    # Nothing left to run (defensive): surface final state.
    record = _refresh(record)
    ctx["record"] = record
    yield sse_service.stream_completed(
        processing_service.final_summary(record, record.final_decision or record.status, "done")
    ).to_sse()


def _build_available_context(prescreen) -> Optional[AvailableContext]:
    vendor_payload = prescreen.vendor
    po_payload = prescreen.po_context
    if vendor_payload is None and po_payload is None:
        return None
    vendor = VendorRecord(**vendor_payload) if vendor_payload else None
    po_context = VerifiedPOContext(**po_payload) if po_payload else None
    return AvailableContext(vendor=vendor, po_context=po_context)


# Re-exported for retry/review workflows.
from src.workflows.retry_workflow import retry_workflow  # noqa: E402  (circular-safe)
from src.workflows.review_workflow import review_workflow  # noqa: E402

_ = (invoice_service_module, approval_service_module)  # keep module refs for patching in tests
_ = Path  # referenced for type clarity in storage paths
