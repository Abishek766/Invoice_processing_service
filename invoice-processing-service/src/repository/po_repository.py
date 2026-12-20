"""PO data access — reads from purchase_orders.json and purchase_order_items.json.

On final approval this module also writes back into those same files
(invoiced_quantity on items, remaining_balance and status on the PO header).

Idempotency: before writing, checks whether the matched items already carry the
invoice's quantities. If they do, a previous approval run already applied the
update — the write is skipped silently.
Both files are mutated inside po_transaction_lock so concurrent approvals for
the same invoice cannot interleave.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from src.repository import po_transaction_lock, read_json_array, write_json_array
from src.schemas.records import POItemRecord, PORecord
from src.utils.datetime_utils import utcnow
from src.utils.exceptions import PORecordNotFoundError

logger = logging.getLogger(__name__)

_SYSTEM = "system"


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------

def _po_rows() -> list[dict[str, Any]]:
    return read_json_array("purchase_orders.json")


def _item_rows() -> list[dict[str, Any]]:
    return read_json_array("purchase_order_items.json")


def get_po_by_number(po_number: str) -> Optional[PORecord]:
    for row in _po_rows():
        if row.get("po_number") == po_number:
            return PORecord(**row)
    return None


def get_po_by_id(po_id: str) -> Optional[PORecord]:
    for row in _po_rows():
        if row.get("po_id") == po_id:
            return PORecord(**row)
    return None


def get_pos_by_vendor(vendor_id: str) -> list[PORecord]:
    return [PORecord(**row) for row in _po_rows() if row.get("vendor_id") == vendor_id]


def get_po_items(po_id: str) -> list[POItemRecord]:
    return [POItemRecord(**row) for row in _item_rows() if row.get("po_id") == po_id]


def po_context_payload(po: PORecord) -> dict[str, Any]:
    """Build the dict sent inside `available_context` to the Deduction Service."""
    items = [item.model_dump(mode="json") for item in get_po_items(po.po_id)]
    return {
        "po_id": po.po_id,
        "po_number": po.po_number,
        "status": po.status,
        "remaining_balance": po.remaining_balance,
        "tax_rate": po.tax_rate,
        "items": items,
    }


# ---------------------------------------------------------------------------
# Approval-only write (idempotent)
# ---------------------------------------------------------------------------

def _already_applied(
    item_rows: list[dict[str, Any]],
    matched_items: list[dict[str, Any]],
    po_id: str,
) -> bool:
    """True if every matched PO item already has the invoice quantity invoiced."""
    by_id = {row.get("po_item_id"): row for row in item_rows if row.get("po_id") == po_id}
    for match in matched_items:
        po_item = match.get("po_item") or {}
        target = by_id.get(po_item.get("po_item_id"))
        if target is None:
            return False
        inv_qty = float(match.get("invoice_item", {}).get("quantity") or 0)
        if float(target.get("invoiced_quantity") or 0) < inv_qty:
            return False
    return True


def apply_po_update(
    *,
    vendor_id: str,
    invoice_number: str,
    po_number: str,
    matched_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Update invoiced quantities and recompute PO remaining balance after approval."""
    now = utcnow()

    with po_transaction_lock():
        po = next(
            (PORecord(**row) for row in _po_rows() if row.get("po_number") == po_number), None
        )
        if po is None:
            raise PORecordNotFoundError(f"PO {po_number} not found")

        item_rows = _item_rows()
        by_item_id = {
            row.get("po_item_id"): row
            for row in item_rows
            if row.get("po_id") == po.po_id
        }

        if _already_applied(item_rows, matched_items, po.po_id):
            logger.warning(
                "PO update skipped (idempotent) vendor=%s invoice=%s po=%s",
                vendor_id, invoice_number, po_number,
            )
            return {
                "status": "skipped_idempotent",
                "reason": "PO items already reflect this invoice's quantities",
                "po_number": po_number,
                "po_status": po.status,
            }

        original_balance = po.remaining_balance
        updated_count = 0

        for match in matched_items:
            po_item_ref = match.get("po_item") or {}
            target = by_item_id.get(po_item_ref.get("po_item_id"))
            if target is None:
                raise PORecordNotFoundError(
                    f"PO item {po_item_ref.get('po_item_id')} not found on PO {po_number}"
                )
            inv_qty = float(match.get("invoice_item", {}).get("quantity") or 0)
            target["invoiced_quantity"] = float(target.get("invoiced_quantity") or 0) + inv_qty
            target["updated_at"] = now.isoformat()
            target["updated_by"] = _SYSTEM
            updated_count += 1

        # Recompute remaining balance.
        items_for_po = [row for row in item_rows if row.get("po_id") == po.po_id]
        remaining = sum(
            (float(row.get("quantity") or 0) - float(row.get("invoiced_quantity") or 0))
            * float(row.get("unit_price") or 0)
            for row in items_for_po
        )
        all_fulfilled = all(
            (float(row.get("quantity") or 0) - float(row.get("invoiced_quantity") or 0)) <= 0
            for row in items_for_po
        )
        new_status = "completed" if all_fulfilled else "partially_completed"

        po_rows = _po_rows()
        for index, row in enumerate(po_rows):
            if row.get("po_id") == po.po_id:
                row["remaining_balance"] = remaining
                row["status"] = new_status
                row["updated_at"] = now.isoformat()
                row["updated_by"] = _SYSTEM
                po_rows[index] = row
                break

        write_json_array("purchase_orders.json", po_rows)
        write_json_array("purchase_order_items.json", item_rows)

    logger.info(
        "PO %s updated: vendor=%s invoice=%s balance %s→%s status=%s items=%d",
        po_number, vendor_id, invoice_number, original_balance, remaining, new_status, updated_count,
    )
    return {
        "status": "updated",
        "po_number": po_number,
        "original_balance": original_balance,
        "new_balance": remaining,
        "po_status": new_status,
        "items_updated": updated_count,
    }
