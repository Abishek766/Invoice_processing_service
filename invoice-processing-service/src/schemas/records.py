"""Record models mirroring the JSON data files (service-owned + shared read models).

All records carry standard audit columns:
  created_at / updated_at  — UTC timestamps
  created_by / updated_by  — actor; defaults to "system" for automated pipeline steps
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

SYSTEM = "system"


# ---------------------------------------------------------------------------
# Shared business data (mirrors the Deduction Service records)
# ---------------------------------------------------------------------------

class VendorRecord(BaseModel):
    vendor_id: str
    vendor_name: str
    gst_number: str | None = None
    contact_details: dict | None = None
    approval_status: str | None = None
    authorized_representatives: list[str] = Field(default_factory=list)
    # audit
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: str = SYSTEM
    updated_by: str = SYSTEM

    @property
    def email(self) -> str | None:
        details = self.contact_details or {}
        value = details.get("email")
        return str(value) if value else None

    @property
    def phone(self) -> str | None:
        details = self.contact_details or {}
        value = details.get("phone")
        return str(value) if value else None


class PORecord(BaseModel):
    po_id: str
    vendor_id: str
    po_number: str
    po_date: str | None = None
    status: str
    total_amount: float | None = None
    remaining_balance: float | None = None
    tax_rate: float | None = None
    # audit
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: str = SYSTEM
    updated_by: str = SYSTEM


class POItemRecord(BaseModel):
    po_item_id: str
    po_id: str
    item_description: str | None = None
    quantity: float = 0.0
    unit_price: float = 0.0
    amount: float | None = None
    invoiced_quantity: float = 0.0
    # audit
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: str = SYSTEM
    updated_by: str = SYSTEM

    @property
    def outstanding_quantity(self) -> float:
        return self.quantity - self.invoiced_quantity


# ---------------------------------------------------------------------------
# Service-owned records
# ---------------------------------------------------------------------------

class InvoiceItemRecord(BaseModel):
    item_description: str | None = None
    quantity: float | None = None
    unit_price: float | None = None
    amount: float | None = None
    po_item_id: str | None = None
    po_line_number: int | None = None


class InvoiceRecord(BaseModel):
    invoice_id: str
    vendor_id: str
    po_id: str | None = None
    invoice_number: str
    invoice_date: str | None = None
    due_date: str | None = None
    # Decimal-serialised strings preserve financial precision
    subtotal_amount: str | None = None
    discount: str | None = None
    ancillary_charges: str | None = None
    tax_rate: str | None = None
    tax_amount: str | None = None
    total_amount: str | None = None
    note: str | None = None
    items: list[InvoiceItemRecord] = Field(default_factory=list)
    # audit
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: str = SYSTEM
    updated_by: str = SYSTEM


class RequestRecord(BaseModel):
    """Request metadata and processing state (one per upload)."""
    request_id: str
    source_type: str  # invoice_extraction | retry | review
    status: str = "processing"  # processing | pending_review | rejected | failed | approved
    current_stage: str | None = None  # Current stage being processed
    review_stage: str | None = None  # Stage where human review is needed (if any)
    final_decision: str | None = None  # approved | rejected | human_review
    # audit
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    created_by: str = SYSTEM
    updated_by: str = SYSTEM


class DocumentRecord(BaseModel):
    """Document data tied to a request (one document per request)."""
    document_id: str  # UUID
    request_id: str  # FK to RequestRecord
    checksum: str  # SHA-256 hash (UNIQUE for duplicate detection)
    file_path: str  # Storage location
    file_name: str  # Original filename
    # Extracted and processed data
    extracted_fields: dict[str, Any] = Field(default_factory=dict)
    deduction_request: dict[str, Any] | None = None
    deduction_response: dict[str, Any] | None = None
    deduction_status: str | None = None
    validation_report: dict[str, Any] | None = None
    # Rejection tracking
    rejection_reason: str | None = None  # Human-readable reason for rejection
    # audit
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: str = SYSTEM
    updated_by: str = SYSTEM


class ProcessingStageRecord(BaseModel):
    """Stage execution audit trail (one or more per document, one per attempt)."""
    stage_id: str  # UUID (unique per stage execution)
    document_id: str  # FK to DocumentRecord
    request_id: str  # FK to RequestRecord (denormalized for query efficiency)
    stage_name: str  # INPUT_VALIDATION | EXTRACTION | REQUIRED_FIELDS_CHECK | ...
    status: str  # completed | failed | skipped
    attempt_number: int  # 1, 2, 3... for retry tracking
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_seconds: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)  # Stage-specific data
    # audit
    created_at: datetime | None = None
    created_by: str = SYSTEM


class ReviewRecord(BaseModel):
    review_id: str
    request_id: str
    processing_stage: str | None = None
    failed_stage_name: str | None = None  # The specific validation stage that failed (e.g., "vendor_validation")
    review_sequence_number: int = 1
    review: str                          # approved | rejected
    remarks: str | None = None
    reason_id: str | None = None
    reviewed_at: datetime | None = None
    # audit
    created_at: datetime | None = None
    updated_at: datetime | None = None
    created_by: str = SYSTEM
    updated_by: str = SYSTEM
