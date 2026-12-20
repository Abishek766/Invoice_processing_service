"""Document persistence: file, checksum, and extraction data storage."""

from __future__ import annotations

import logging
from typing import Any, Optional
import uuid

from src.repository import file_lock, read_json_array, write_json_array
from src.schemas.records import DocumentRecord
from src.utils.datetime_utils import utcnow

logger = logging.getLogger(__name__)

FILENAME = "documents.json"


def _rows() -> list[dict[str, Any]]:
    return read_json_array(FILENAME)


def _persist(rows: list[dict[str, Any]]) -> None:
    write_json_array(FILENAME, rows)


def create_document(
    *,
    request_id: str,
    checksum: str,
    file_path: str,
    file_name: str,
) -> DocumentRecord:
    """Create a new document record."""
    document_id = str(uuid.uuid4())
    record = DocumentRecord(
        document_id=document_id,
        request_id=request_id,
        checksum=checksum,
        file_path=file_path,
        file_name=file_name,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    with file_lock(FILENAME):
        rows = _rows()
        rows.append(record.model_dump(mode="json"))
        _persist(rows)
    logger.info("created document %s for request %s", document_id, request_id)
    return record


def get_document(document_id: str) -> Optional[DocumentRecord]:
    """Get a document by ID."""
    for row in _rows():
        if row.get("document_id") == document_id:
            return DocumentRecord(**row)
    return None


def get_document_by_request(request_id: str) -> Optional[DocumentRecord]:
    """Get document for a request (one-to-one relationship)."""
    for row in _rows():
        if row.get("request_id") == request_id:
            return DocumentRecord(**row)
    return None


def find_by_checksum(checksum: str) -> Optional[DocumentRecord]:
    """Find a document by checksum to detect duplicate file uploads."""
    for row in _rows():
        if row.get("checksum") == checksum:
            return DocumentRecord(**row)
    return None


def update_document(record: DocumentRecord) -> DocumentRecord:
    """Update an existing document record."""
    record.updated_at = utcnow()
    payload = record.model_dump(mode="json")
    with file_lock(FILENAME):
        rows = _rows()
        for index, row in enumerate(rows):
            if row.get("document_id") == record.document_id:
                rows[index] = payload
                break
        else:
            rows.append(payload)
        _persist(rows)
    return record


def update_document_state(
    document_id: str,
    *,
    extracted_fields: Optional[dict[str, Any]] = None,
    deduction_request: Optional[dict[str, Any]] = None,
    deduction_response: Optional[dict[str, Any]] = None,
    deduction_status: Optional[str] = None,
    validation_report: Optional[dict[str, Any]] = None,
    rejection_reason: Optional[str] = None,
) -> Optional[DocumentRecord]:
    """Update document state fields."""
    record = get_document(document_id)
    if record is None:
        logger.error("update_document_state: document %s not found", document_id)
        return None
    if extracted_fields is not None:
        record.extracted_fields = extracted_fields
    if deduction_request is not None:
        record.deduction_request = deduction_request
    if deduction_response is not None:
        record.deduction_response = deduction_response
    if deduction_status is not None:
        record.deduction_status = deduction_status
    if validation_report is not None:
        record.validation_report = validation_report
    if rejection_reason is not None:
        record.rejection_reason = rejection_reason
    return update_document(record)
