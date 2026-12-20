"""Schemas for external client payloads: LlamaParse/Groq extraction and the Deduction API.

Request/response contract mirrors the Deduction Service schemas
(`src/schemas/request.py`, `src/schemas/response.py` of invoice-deduction-service).
"""

from __future__ import annotations

from typing import Any, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.schemas.records import POItemRecord, VendorRecord


class ExtractedItem(BaseModel):
    description: str | None = None
    quantity: float | None = None
    unit_price: float | None = None
    amount: float | None = None


class ExtractedDocument(BaseModel):
    model_config = ConfigDict(extra="allow")   # invoices vary widely in structure

    invoice_number: str | None = None
    invoice_date: str | None = None
    due_date: str | None = None
    vendor_name: str | None = None
    vendor_email: str | None = None
    vendor_contact: str | None = None
    gst_number: str | None = None
    po_number: str | None = None
    signature: str | None = None
    authorized_signatory: str | None = None
    tax_amount: float | None = None
    tax_rate: float | None = None
    total_amount: float | None = None
    subtotal: float | None = None
    items: list[ExtractedItem] = Field(default_factory=list)


class VerifiedPOContext(BaseModel):
    """PO record verified upstream; presence skips PO identification in the Deduction Service."""

    po_number: str
    status: str
    remaining_balance: float
    tax_rate: float | None = None
    items: list[POItemRecord] = Field(default_factory=list)


class AvailableContext(BaseModel):
    """Pre-verified data supplied upstream; consumed by the Deduction Service as-is."""

    vendor: VendorRecord | None = None
    po_context: VerifiedPOContext | None = None


class DeductionRequestPayload(BaseModel):
    """POST /Deduction request body sent by clients/deduction_client.py."""

    request_id: str = Field(..., min_length=1)
    missing_fields: List[str] = Field(..., min_length=1)
    extracted_document: ExtractedDocument
    available_context: Optional[AvailableContext] = None


class DetectedField(BaseModel):
    value: Any
    confidence: float = Field(..., ge=0.0, le=1.0)


class UnresolvedField(BaseModel):
    field_name: str
    reason: str


class InvoiceValidationResult(BaseModel):
    invoice_number_check: Literal["passed", "failed"]
    invoice_date_check: Literal["passed", "failed"]
    signature_check: Literal["passed", "failed", "unverifiable_no_vendor"]
    overall_result: Literal["accepted", "human_review"]


class DeductionResultPayload(BaseModel):
    request_id: str
    decision: Literal["completed", "human_review", "rejected"]
    detected_fields: dict[str, DetectedField] = Field(default_factory=dict)
    unresolved_fields: list[UnresolvedField] = Field(default_factory=list)
    invoice_validation: InvoiceValidationResult | None = None
    remarks: str | None = None


class DeductionFinalEvent(BaseModel):
    """Final SSE event parsed from the Deduction Service stream."""

    stream_status: Literal["stream_completed", "stream_failed"]
    decision: Optional[Literal["completed", "human_review", "rejected"]] = None
    result: Optional[DeductionResultPayload] = None
    error: Optional[str] = None
