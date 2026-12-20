"""Approved-invoice persistence with vendor/invoice number lookups."""

from __future__ import annotations

import logging
from typing import Optional

from src.repository import file_lock, read_json_array, write_json_array
from src.schemas.records import InvoiceRecord
from src.utils.datetime_utils import utcnow
from src.utils.id_generator import new_invoice_id

logger = logging.getLogger(__name__)

FILENAME = "invoices.json"


def _rows() -> list[dict]:
    return read_json_array(FILENAME)


def create_invoice(record: InvoiceRecord) -> InvoiceRecord:
    record.invoice_id = record.invoice_id or new_invoice_id()
    record.created_at = record.created_at or utcnow()
    record.updated_at = record.created_at
    with file_lock(FILENAME):
        rows = _rows()
        rows.append(record.model_dump(mode="json"))
        write_json_array(FILENAME, rows)
    logger.info("invoice %s stored (vendor=%s)", record.invoice_id, record.vendor_id)
    return record


def find_by_vendor_and_invoice_number(vendor_id: str, invoice_number: str) -> Optional[InvoiceRecord]:
    for row in _rows():
        if row.get("vendor_id") == vendor_id and row.get("invoice_number") == invoice_number:
            return InvoiceRecord(**row)
    return None
