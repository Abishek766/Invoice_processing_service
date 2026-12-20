"""Decision mapping: Deduction Service outcomes and approval outcomes → request state."""

from __future__ import annotations

import logging
from typing import Any

from src.config.constants import DEDUCTION_DECISION_STATUS, RequestStatus
from src.repository import request_repository, document_repository
from src.schemas.client import DeductionFinalEvent
from src.schemas.records import RequestRecord, DocumentRecord
from src.utils.datetime_utils import utcnow

logger = logging.getLogger(__name__)


def merge_detected_fields(extracted_fields: dict[str, Any], final: DeductionFinalEvent) -> dict[str, Any]:
    """Merge detected field values from Deduction Service into the extracted-fields map.
    
    Structure:
    detected_fields: {
        "po_identification": {
            "value": {"po_number": "PO-2026-0004", "po_id": "PO004"},
            "confidence": 1.0
        },
        "tax_deduction": {
            "value": {...},
            "confidence": 1.0
        }
    }
    
    Flattens the nested structure and merges top-level fields (po_number, tax_amount, etc.)
    """
    merged = dict(extracted_fields or {})
    if final.result is None:
        return merged
    
    detected_fields = final.result.detected_fields or {}
    
    for field_category, detected in detected_fields.items():
        # detected is a DetectedField with structure: {"value": {...}, "confidence": float}
        if detected is None:
            continue
        
        # Handle Pydantic model
        if hasattr(detected, 'value'):
            value = detected.value
        # Handle raw dict
        elif isinstance(detected, dict):
            value = detected.get("value")
        else:
            continue
        
        if value is None:
            continue
        
        # If value is a dict, flatten and merge its keys
        if isinstance(value, dict):
            # Merge all keys from the value dict into merged
            for key, val in value.items():
                if val is not None:
                    merged[key] = val
        else:
            # If value is a scalar, store it with the field_category as key
            merged[field_category] = value
    
    return merged


def apply_deduction_outcome(
    request: RequestRecord, final: DeductionFinalEvent, document: DocumentRecord | None = None
) -> RequestRecord:
    """Apply the Deduction decision → status mapping.
    
    Updates both request and document records based on deduction outcome.
    """
    if document is None:
        logger.warning("apply_deduction_outcome called without document record for %s", request.request_id)
        return request
    
    # Update document with deduction response and status
    document_repository.update_document_state(
        document.document_id,
        deduction_response=final.result.model_dump(mode="json") if final.result is not None else None,
        deduction_status=final.decision,
        extracted_fields=merge_detected_fields(document.extracted_fields, final),
    )
    
    # Update request status based on decision
    status = DEDUCTION_DECISION_STATUS.get(final.decision or "", RequestStatus.FAILED)
    
    if status is RequestStatus.REJECTED:
        remarks = final.result.remarks if final.result is not None else None
        rejection_reason = remarks or "rejected by Deduction Service"
        
        request_repository.update_request_state(
            request.request_id,
            status="rejected",
            final_decision="rejected",
            completed=True,
        )
        document_repository.update_document_state(
            document.document_id,
            rejection_reason=rejection_reason,
        )
        request = request_repository.get_request(request.request_id) or request
    else:
        # completed → stays PROCESSING and proceeds to the Approval Layer
        request_repository.update_request_state(request.request_id, status=status.value)
        request = request_repository.get_request(request.request_id) or request
    
    logger.info(
        "deduction outcome applied: request=%s decision=%s status=%s",
        request.request_id, final.decision, request.status,
    )
    return request
