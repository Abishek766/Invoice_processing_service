"""Processing request persistence: request metadata only (split from documents and stages)."""

from __future__ import annotations

import logging
from typing import Any, Optional

from src.repository import file_lock, read_json_array, write_json_array
from src.schemas.records import RequestRecord
from src.utils.datetime_utils import utcnow
from src.utils.id_generator import new_request_id

logger = logging.getLogger(__name__)

FILENAME = "requests.json"


def _rows() -> list[dict[str, Any]]:
    return read_json_array(FILENAME)


def _persist(rows: list[dict[str, Any]]) -> None:
    write_json_array(FILENAME, rows)


def generate_request_id() -> str:
    candidate = new_request_id(existing_count=len(_rows()))
    existing = {row.get("request_id") for row in _rows()}
    while candidate in existing:
        candidate = new_request_id(existing_count=len(_rows()) + 1) + "-" + candidate[-4:]
    return candidate


def create_request(
    *,
    request_id: str,
    source_type: str,
    status: str = "processing",
    current_stage: Optional[str] = None,
) -> RequestRecord:
    """Create a new request."""
    record = RequestRecord(
        request_id=request_id,
        source_type=source_type,
        status=status,
        current_stage=current_stage,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    with file_lock(FILENAME):
        rows = _rows()
        rows.append(record.model_dump(mode="json"))
        _persist(rows)
    logger.info("created request %s (source_type=%s)", request_id, source_type)
    return record


def get_request(request_id: str) -> Optional[RequestRecord]:
    """Get a request by ID."""
    for row in _rows():
        if row.get("request_id") == request_id:
            return RequestRecord(**row)
    return None


def get_all_requests() -> list[RequestRecord]:
    """Get all requests."""
    return [RequestRecord(**row) for row in _rows()]


def update_request(record: RequestRecord) -> RequestRecord:
    """Update an existing request."""
    record.updated_at = utcnow()
    payload = record.model_dump(mode="json")
    with file_lock(FILENAME):
        rows = _rows()
        for index, row in enumerate(rows):
            if row.get("request_id") == record.request_id:
                rows[index] = payload
                break
        else:
            rows.append(payload)
        _persist(rows)
    return record


def update_request_state(
    request_id: str,
    *,
    status: Optional[str] = None,
    current_stage: Optional[str] = None,
    review_stage: Optional[str] = None,
    final_decision: Optional[str] = None,
    completed: bool = False,
) -> Optional[RequestRecord]:
    """Update request state fields."""
    record = get_request(request_id)
    if record is None:
        logger.error("update_request_state: request %s not found", request_id)
        return None
    if status is not None:
        record.status = status
    if current_stage is not None:
        record.current_stage = current_stage
    if review_stage is not None:
        record.review_stage = review_stage
    if final_decision is not None:
        record.final_decision = final_decision
    if completed:
        record.completed_at = utcnow()
    return update_request(record)
