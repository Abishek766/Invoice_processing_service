"""Pre-streaming form input validation for POST /processing_invoice."""

from __future__ import annotations

from typing import Optional

from src.config.constants import SourceType
from src.repository.document_repository import find_by_checksum
from src.utils.checksum import sha256_bytes
from src.utils.exceptions import InvalidSourceTypeError, MissingRejectionDetailsError, DuplicateInvoiceError


def validate_form(
    source_type: Optional[str],
    request_id: Optional[str],
    review: Optional[str],
    reason: Optional[str],
    reason_id: Optional[str],
    has_invoice_file: bool,
) -> SourceType:
    """Validate the multipart form combination; raises pre-streaming HTTP errors."""
    if not source_type:
        raise InvalidSourceTypeError("source_type form field is required")
    try:
        source = SourceType(source_type)
    except ValueError as exc:
        raise InvalidSourceTypeError(
            f"Invalid source_type '{source_type}'; expected one of: "
            "invoice_extraction, retry, review"
        ) from exc

    if source is SourceType.INVOICE_EXTRACTION and not has_invoice_file:
        raise InvalidSourceTypeError("invoice file is required for source_type=invoice_extraction")

    if source in (SourceType.RETRY, SourceType.REVIEW) and not request_id:
        raise InvalidSourceTypeError(f"request_id is required for source_type={source.value}")

    if source is SourceType.RETRY and review:
        raise InvalidSourceTypeError("review fields are not accepted for source_type=retry")

    if source is SourceType.REVIEW:
        if review not in ("approved", "rejected"):
            raise InvalidSourceTypeError(
                "review must be 'approved' or 'rejected' for source_type=review"
            )
        if review == "rejected":
            validate_rejection_details(reason)

    return source


def validate_rejection_details(reason: Optional[str]) -> None:
    if not reason or not str(reason).strip():
        raise MissingRejectionDetailsError("reason is required when review=rejected")


def validate_duplicate_invoice(file_bytes: bytes) -> None:
    """Check if this file (by checksum) has already been processed."""
    checksum = sha256_bytes(file_bytes)
    existing = find_by_checksum(checksum)
    if existing:
        raise DuplicateInvoiceError(
            f"This file has already been processed. "
            f"Request ID: {existing.request_id}"
        )
