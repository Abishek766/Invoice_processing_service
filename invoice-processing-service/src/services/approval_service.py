"""Approval Layer orchestration: stage sequencing context and approval-only effects."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, Optional

from src.clients.groq_client import GroqClient
from src.config.constants import ApprovalStage
from src.repository import invoice_repository
from src.repository import vendor_repository, po_repository
from src.schemas.client import ExtractedDocument
from src.schemas.records import InvoiceItemRecord, InvoiceRecord, RequestRecord, DocumentRecord
from src.services import validation_service
from src.utils.datetime_utils import utcnow
from src.utils.id_generator import new_invoice_id

logger = logging.getLogger(__name__)


class ApprovalService:
    """Executes the seven Approval Layer stages; stages 1–6 validate, stage 7 mutates POs."""

    def __init__(self, groq: Optional[GroqClient] = None) -> None:
        self.groq = groq

    def po_context_for(self, document: ExtractedDocument) -> dict[str, Any]:
        """Load PO context for the invoice's PO number (empty when unknown)."""
        if not document.po_number:
            return {}
        po = po_repository.get_po_by_number(document.po_number)
        if po is None:
            return {}
        return po_repository.po_context_payload(po)

    async def run_stage(
        self,
        stage: ApprovalStage,
        *,
        document: ExtractedDocument,
        po_context: dict[str, Any],
        thresholds,
        matched_items: list[dict[str, Any]],
        vendor_id: Optional[str] = None,
        request_id: str = "",
    ):
        """Run one approval stage; returns (ValidationResult, updated matched_items)."""
        if stage is ApprovalStage.VENDOR_VALIDATION:
            result = validation_service.validate_vendor(document, thresholds)
            vendor_id = (result.data or {}).get("vendor_id")
            return result, [], vendor_id

        if stage is ApprovalStage.INVOICE_VALIDATION:
            effective_vendor = vendor_id or ""
            result = validation_service.validate_invoice_header(
                document, vendor_id=effective_vendor, request_id=request_id
            )
            return result, [], vendor_id

        if stage is ApprovalStage.ITEM_VALIDATION:
            from src.schemas.records import POItemRecord

            po_item_records: list[POItemRecord] = []
            if po_context.get("po_id"):
                po_item_records = po_repository.get_po_items(po_context["po_id"])
            if not po_item_records and po_context.get("items"):
                po_item_records = [POItemRecord(**item) for item in po_context["items"]]
            result, matched = await validation_service.validate_items(
                document, po_item_records, thresholds=thresholds, groq=self.groq
            )
            return result, matched, vendor_id

        if stage is ApprovalStage.TOTAL_AMOUNT_VALIDATION:
            result = validation_service.validate_total_amount(
                document, po_context, matched_items, thresholds
            )
            return result, matched_items, vendor_id

        if stage is ApprovalStage.TAX_VALIDATION:
            result = validation_service.validate_tax(
                document, po_context, matched_items, thresholds
            )
            return result, matched_items, vendor_id

        if stage is ApprovalStage.FINAL_APPROVAL:
            raise ValueError("final approval aggregates via validation_service.final_approval")

        raise ValueError(f"unsupported stage: {stage}")

    def build_invoice_record(
        self,
        *,
        request: RequestRecord,
        document: ExtractedDocument,
        vendor_id: str,
        po_context: dict[str, Any],
        document_record: 'DocumentRecord' = None,
    ) -> InvoiceRecord:
        """Create the Invoice record (called only after final approval)."""
        items = [
            InvoiceItemRecord(
                item_description=item.description,
                quantity=item.quantity,
                unit_price=item.unit_price,
                amount=item.amount,
                po_item_id=None,
            )
            for item in document.items
        ]
        return InvoiceRecord(
            invoice_id=new_invoice_id(),
            vendor_id=vendor_id,
            po_id=po_context.get("po_id"),
            invoice_number=str(document.invoice_number or ""),
            invoice_date=document.invoice_date,
            due_date=document.due_date,
            subtotal_amount=_amount(document.subtotal),
            tax_amount=_amount(document.tax_amount),
            tax_rate=_amount(document.tax_rate),
            total_amount=_amount(document.total_amount),
            items=items,
            created_at=utcnow(),
            updated_at=utcnow(),
        )

    def persist_invoice(self, record: InvoiceRecord) -> InvoiceRecord:
        result = invoice_repository.create_invoice(record)
        logger.info(
            "INVOICE_PERSIST — invoice_id=%s invoice_number=%s vendor_id=%s total=%s",
            result.invoice_id, result.invoice_number, result.vendor_id, result.total_amount,
        )
        return result

    def update_po(
        self,
        *,
        vendor_id: str,
        invoice_number: str,
        po_number: str,
        matched_items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Stage 7 — idempotent PO quantity/balance update (approval only)."""
        logger.info(
            "PO_UPDATE — vendor_id=%s po_number=%s invoice_number=%s items=%d",
            vendor_id, po_number, invoice_number, len(matched_items),
        )
        result = po_repository.apply_po_update(
            vendor_id=vendor_id,
            invoice_number=invoice_number,
            po_number=po_number,
            matched_items=matched_items,
        )
        logger.info(
            "PO_UPDATE — status=%s original_balance=%s new_balance=%s",
            result.get("status"), result.get("original_balance"), result.get("new_balance"),
        )
        return result


def _amount(value) -> Optional[str]:
    """Serialise amounts as Decimal-preserving strings."""
    if value is None:
        return None
    return str(Decimal(str(value)))
