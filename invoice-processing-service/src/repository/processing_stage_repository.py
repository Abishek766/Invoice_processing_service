"""Processing stages persistence: audit trail of stage executions."""

from __future__ import annotations

import logging
from typing import Any, Optional
import uuid
from datetime import datetime

from src.repository import file_lock, read_json_array, write_json_array
from src.schemas.records import ProcessingStageRecord
from src.utils.datetime_utils import utcnow

logger = logging.getLogger(__name__)

FILENAME = "processing_stages.json"


def _rows() -> list[dict[str, Any]]:
    return read_json_array(FILENAME)


def _persist(rows: list[dict[str, Any]]) -> None:
    write_json_array(FILENAME, rows)


def create_stage(
    *,
    document_id: str,
    request_id: str,
    stage_name: str,
    status: str,
) -> ProcessingStageRecord:
    """Create a new processing stage record."""
    stage_id = str(uuid.uuid4())
    
    # Find attempt number for this stage
    rows = _rows()
    attempt_number = 1
    for row in rows:
        if row.get("document_id") == document_id and row.get("stage_name") == stage_name:
            attempt_number = max(attempt_number, row.get("attempt_number", 0) + 1)
    
    record = ProcessingStageRecord(
        stage_id=stage_id,
        document_id=document_id,
        request_id=request_id,
        stage_name=stage_name,
        status=status,
        attempt_number=attempt_number,
        started_at=utcnow(),
        completed_at=utcnow(),
        created_at=utcnow(),
    )
    
    with file_lock(FILENAME):
        rows = _rows()
        rows.append(record.model_dump(mode="json"))
        _persist(rows)
    
    logger.info(
        "created stage %s (document=%s, stage=%s, attempt=%d)",
        stage_id, document_id, stage_name, attempt_number
    )
    return record


def get_stage(stage_id: str) -> Optional[ProcessingStageRecord]:
    """Get a processing stage by ID."""
    for row in _rows():
        if row.get("stage_id") == stage_id:
            return ProcessingStageRecord(**row)
    return None


def get_stages_for_document(document_id: str) -> list[ProcessingStageRecord]:
    """Get all processing stages for a document."""
    stages = []
    for row in _rows():
        if row.get("document_id") == document_id:
            stages.append(ProcessingStageRecord(**row))
    return sorted(stages, key=lambda s: (s.stage_name, s.attempt_number))


def get_stages_for_request(request_id: str) -> list[ProcessingStageRecord]:
    """Get all processing stages for a request."""
    stages = []
    for row in _rows():
        if row.get("request_id") == request_id:
            stages.append(ProcessingStageRecord(**row))
    return sorted(stages, key=lambda s: (s.started_at or datetime.min,))


def get_last_failed_stage(request_id: str) -> Optional[ProcessingStageRecord]:
    """Get the last (most recent) failed stage for a request.
    
    Query: WHERE request_id=?? AND status='failed' ORDER BY created_at DESC LIMIT 1
    """
    failed_stages = []
    for row in _rows():
        if row.get("request_id") == request_id and row.get("status") == "failed":
            failed_stages.append(ProcessingStageRecord(**row))
    
    if not failed_stages:
        return None
    
    # Sort by created_at descending and get the most recent one
    failed_stages.sort(key=lambda s: s.created_at or datetime.min, reverse=True)
    return failed_stages[0]


def update_stage(record: ProcessingStageRecord) -> ProcessingStageRecord:
    """Update an existing processing stage record."""
    payload = record.model_dump(mode="json")
    with file_lock(FILENAME):
        rows = _rows()
        for index, row in enumerate(rows):
            if row.get("stage_id") == record.stage_id:
                rows[index] = payload
                break
        else:
            rows.append(payload)
        _persist(rows)
    return record


def mark_stage_completed(stage_id: str, metadata: Optional[dict[str, Any]] = None) -> Optional[ProcessingStageRecord]:
    """Mark a stage as completed."""
    record = get_stage(stage_id)
    if record is None:
        logger.error("mark_stage_completed: stage %s not found", stage_id)
        return None
    
    record.status = "completed"
    record.completed_at = utcnow()
    if record.started_at and record.completed_at:
        duration = (record.completed_at - record.started_at).total_seconds()
        record.duration_seconds = duration
    if metadata is not None:
        record.metadata = metadata
    
    return update_stage(record)


def mark_stage_failed(
    stage_id: str,
    error_message: str,
    metadata: Optional[dict[str, Any]] = None,
) -> Optional[ProcessingStageRecord]:
    """Mark a stage as failed."""
    record = get_stage(stage_id)
    if record is None:
        logger.error("mark_stage_failed: stage %s not found", stage_id)
        return None
    
    record.status = "failed"
    record.completed_at = utcnow()
    if record.started_at and record.completed_at:
        duration = (record.completed_at - record.started_at).total_seconds()
        record.duration_seconds = duration
    
    if metadata is None:
        metadata = {}
    metadata["error_message"] = error_message
    record.metadata = metadata
    
    return update_stage(record)
