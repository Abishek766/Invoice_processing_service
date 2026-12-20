"""Pipeline constants: stages, statuses, and the required-fields schema."""

from __future__ import annotations

from enum import Enum


class SourceType(str, Enum):
    INVOICE_EXTRACTION = "invoice_extraction"
    RETRY = "retry"
    REVIEW = "review"


class RequestStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    APPROVED = "approved"
    REJECTED = "rejected"
    HUMAN_REVIEW = "human_review"
    FAILED = "failed"


class ProcessingStage(str, Enum):
    """Function checkpoints stored in `RequestRecord.processing_stage`.

    The value names the function retry/resume logic should re-enter.
    """

    EXTRACTION = "extraction"
    CONFIDENCE_SCORE_CHECK = "confidence_score_check"
    EXTRACTION_COVERAGE_CHECK = "extraction_coverage_check"
    REQUIRED_FIELDS_CHECK = "required_fields_check"
    DEDUCTION_SERVICE_CALL = "deduction_service_call"
    APPROVAL_LAYER = "approval_layer"


class ApprovalStage(str, Enum):
    VENDOR_VALIDATION = "vendor_validation"
    INVOICE_VALIDATION = "invoice_validation"
    ITEM_VALIDATION = "item_validation"
    TOTAL_AMOUNT_VALIDATION = "total_amount_validation"
    TAX_VALIDATION = "tax_validation"
    FINAL_APPROVAL = "final_approval"
    PO_UPDATE = "po_update"


class Scenario(str, Enum):
    ALL_MISSING = "all_missing"
    ALL_PRESENT = "all_present"
    SOME_MISSING = "some_missing"


# Required-fields schema (DESIGN.md §5.0). Keys mirror `ExtractedDocument` fields.
REQUIRED_FIELDS: dict[str, dict[str, list[str]]] = {
    "vendor_details": {
        "mandatory": ["vendor_name"],
        "at_least_one_required": ["gst_number", "vendor_email", "vendor_contact"],
    },
    "invoice_details": {
        "mandatory": ["invoice_number", "invoice_date", "due_date"],
    },
    "po_details": {
        "mandatory": ["po_number"],
    },
    "item_details": {
        "mandatory": ["items"],
    },
    "financial_details": {
        "mandatory": ["tax_amount", "total_amount"],
    },
}

# Deduction Service decision → request status.
DEDUCTION_DECISION_STATUS = {
    "completed": RequestStatus.PROCESSING,
    "human_review": RequestStatus.HUMAN_REVIEW,
    "rejected": RequestStatus.REJECTED,
}

REJECTION_REASON_CODES = {
    "all_required_fields_missing": "All required fields are missing from the extracted invoice",
    "vendor_not_authorized": "Vendor is not present in the approved vendor records",
    "po_not_found": "Purchase order referenced by the invoice does not exist",
    "po_status_not_billable": "Purchase order status is not eligible for invoicing",
    "duplicate_invoice": "Invoice number already processed for this vendor",
    "invoice_confidence_below_threshold": "Invoice confidence score below the rejection threshold",
    "extraction_coverage_below_threshold": "Extraction coverage below the rejection threshold",
}
