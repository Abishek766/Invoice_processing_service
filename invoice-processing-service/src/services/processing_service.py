"""Cross-cutting processing helpers: audit logging, stage persistence, final summaries."""

from __future__ import annotations

import logging
import traceback
from typing import Any, Optional

from src.repository import request_repository, document_repository, processing_stage_repository
from src.repository.error_log_repository import append_error_log
from src.repository.llm_log_repository import append_llm_log
from src.schemas.log_entry import ErrorLogEntry, LLMLogEntry
from src.schemas.records import RequestRecord
from src.utils.datetime_utils import utcnow
from src.utils.id_generator import new_error_id, new_log_id

logger = logging.getLogger(__name__)


def log_llm(
    *,
    request_id: str,
    processing_stage: str,
    service_name: str,
    model_name: str,
    input_tokens: Optional[int],
    output_tokens: Optional[int],
    processing_time_ms: Optional[float],
) -> None:
    append_llm_log(
        LLMLogEntry(
            log_id=new_log_id(),
            request_id=request_id,
            service_name=service_name,
            model_name=model_name,
            processing_stage=processing_stage,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            processing_time=processing_time_ms or 0.0,
            created_at=utcnow(),
        )
    )


def log_error(*, request_id: str, processing_stage: Optional[str], exc: BaseException) -> None:
    append_error_log(
        ErrorLogEntry(
            error_id=new_error_id(),
            request_id=request_id,
            processing_stage=processing_stage,
            error_type=type(exc).__name__,
            error_message=str(exc),
            stack_trace="".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
            created_at=utcnow(),
        )
    )


def stage_succeeded(
    document_id: str, request_id: str, stage_name: str, message: Optional[str] = None
) -> None:
    """Record a stage as successfully completed and update request current_stage."""
    stage = processing_stage_repository.create_stage(
        document_id=document_id,
        request_id=request_id,
        stage_name=stage_name,
        status="completed",
    )
    metadata = {"message": message} if message else {}
    processing_stage_repository.mark_stage_completed(stage.stage_id, metadata=metadata)
    
    # Update request's current_stage to track progress
    request_repository.update_request_state(
        request_id,
        current_stage=stage_name,
    )
    logger.info(
        "[%s] stage_succeeded: recorded completion of %s",
        request_id, stage_name,
    )


def stage_failed(
    document_id: str, request_id: str, stage_name: str, exc: BaseException
) -> None:
    """Record a stage as failed and update request current_stage."""
    stage = processing_stage_repository.create_stage(
        document_id=document_id,
        request_id=request_id,
        stage_name=stage_name,
        status="failed",
    )
    processing_stage_repository.mark_stage_failed(
        stage.stage_id, error_message=str(exc)
    )
    
    # Update request's current_stage so retry can find the failed stage
    request_repository.update_request_state(
        request_id,
        current_stage=stage_name,
    )
    logger.info(
        "[%s] stage_failed: recorded failure at %s, updated current_stage",
        request_id, stage_name,
    )


def mark_failure(request_id: str, exc: BaseException, stage: Optional[str]) -> None:
    request_repository.update_request_state(
        request_id,
        status="failed",
        final_decision="rejected",
        completed=True,
    )
    try:
        log_error(request_id=request_id, processing_stage=stage, exc=exc)
    except Exception:  # noqa: BLE001 — audit logging must never mask the failure path
        logger.exception("failed to persist error log entry for %s", request_id)


def final_summary(record: RequestRecord, decision: str, message: str) -> dict[str, Any]:
    return {
        "request_id": record.request_id,
        "status": record.status,
        "decision": decision,
        "final_decision": record.final_decision,
        "message": message,
    }
