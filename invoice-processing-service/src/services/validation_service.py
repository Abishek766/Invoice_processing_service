"""Validation logic: extraction gates and the Approval Layer stage rules.

Stages 1–6 are pure business validation; Stage 7 (PO update) lives in
`approval_service` because it mutates shared data.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Optional

from src.clients.groq_client import GroqClient
from src.config.constants import ApprovalStage
from src.config.settings import ThresholdConfig
from src.prompts.loader import load_prompt
from src.repository import invoice_repository
from src.repository import vendor_repository, po_repository
from src.schemas.client import ExtractedDocument
from src.schemas.records import POItemRecord, VendorRecord
from src.schemas.state import (
    PrescreenResult,
    RequiredFieldsAssessment,
    ValidationResult,
)

logger = logging.getLogger(__name__)

_JSON_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def _decimal(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return result


# --- Extraction gates ---


def assess_required_fields(document: ExtractedDocument) -> RequiredFieldsAssessment:
    """Classify extraction into all_missing / all_present / some_missing (DESIGN §5.1)."""
    fields = document.model_dump()

    def present(key: str) -> bool:
        value = fields.get(key)
        return value is not None and value != "" and value != []

    items_ok = bool(fields.get("items")) and all(
        item.get("description") and item.get("quantity") is not None and item.get("unit_price") is not None
        for item in fields.get("items", [])
    )
    vendor_identity_ok = any(
        present(key) for key in ("gst_number", "vendor_email", "vendor_contact")
    )

    required_keys = [
        "vendor_name",
        "invoice_number",
        "invoice_date",
        "due_date",
        "po_number",
        "tax_amount",
        "total_amount",
    ]
    present_flags = {key: present(key) for key in required_keys}
    present_flags["vendor_identity"] = vendor_identity_ok
    present_flags["items"] = items_ok

    missing_fields: list[str] = [
        key for key in required_keys if not present_flags[key]
    ]
    if not vendor_identity_ok:
        missing_fields.extend(["gst_number", "vendor_email", "vendor_contact"])
    if not items_ok:
        missing_fields.append("items")

    total_required = len(present_flags)
    present_count = sum(1 for flag in present_flags.values() if flag)
    coverage = present_count / total_required if total_required else 0.0

    if present_count == 0:
        scenario = "all_missing"
    elif not missing_fields:
        scenario = "all_present"
    else:
        scenario = "some_missing"

    return RequiredFieldsAssessment(
        scenario=scenario,
        missing_fields=missing_fields,
        present_fields=[key for key, flag in present_flags.items() if flag],
        coverage=coverage,
    )


def confidence_score_check(
    extracted_doc: ExtractedDocument, thresholds: ThresholdConfig
) -> ValidationResult:
    """
    Gate on invoice confidence score (LLM confidence in extraction quality).
    
    Three outcomes:
    - If confidence < rejection_threshold → REJECT
    - If rejection_threshold <= confidence < acceptance_threshold → REQUEST HUMAN REVIEW
    - If confidence >= acceptance_threshold → ACCEPT and continue
    """
    stage = "confidence_score_check"
    confidence_score = extracted_doc.invoice_confidence_score or 0.0
    confidence_pct = confidence_score * 100
    
    # Below rejection threshold → REJECT
    if confidence_score < thresholds.confidence_rejection_threshold:
        return ValidationResult(
            stage=stage,
            passed=False,
            outcome="reject",
            details=(
                f"invoice confidence score {confidence_pct:.1f}% is below the rejection threshold "
                f"({thresholds.confidence_rejection_threshold * 100:.0f}%)"
            ),
            data={"confidence_score": confidence_score},
        )
    
    # Between rejection and acceptance thresholds → REQUEST HUMAN REVIEW
    if confidence_score < thresholds.confidence_acceptance_threshold:
        return ValidationResult(
            stage=stage,
            passed=False,  # Not fully passed, needs review
            outcome="review",  # ← NEW: Request human review
            details=(
                f"invoice confidence score {confidence_pct:.1f}% is between rejection "
                f"({thresholds.confidence_rejection_threshold * 100:.0f}%) and acceptance "
                f"({thresholds.confidence_acceptance_threshold * 100:.0f}%) thresholds. "
                f"Requires human review."
            ),
            data={
                "confidence_score": confidence_score,
                "rejection_threshold": thresholds.confidence_rejection_threshold,
                "acceptance_threshold": thresholds.confidence_acceptance_threshold,
            },
        )
    
    # Above acceptance threshold → ACCEPT and continue
    return ValidationResult(
        stage=stage,
        passed=True,
        outcome="accept",
        details=f"invoice confidence score {confidence_pct:.1f}% passed the confidence gate",
        data={
            "confidence_score": confidence_score,
            "acceptance_threshold": thresholds.confidence_acceptance_threshold,
        },
    )


def extraction_coverage_check(
    assessment: RequiredFieldsAssessment, thresholds: ThresholdConfig
) -> ValidationResult:
    """
    Gate on extraction coverage (% of required fields that were extracted).
    
    Checks if we have extracted enough required fields to proceed.
    This is AFTER invoice_confidence_score check.
    """
    stage = "extraction_coverage_check"
    coverage_pct = assessment.coverage * 100
    
    # Below rejection threshold → REJECT
    if assessment.coverage < thresholds.confidence_rejection_threshold:
        return ValidationResult(
            stage=stage,
            passed=False,
            outcome="reject",
            details=(
                f"extraction coverage {coverage_pct:.1f}% is below the rejection threshold "
                f"({thresholds.confidence_rejection_threshold * 100:.0f}%)"
            ),
            data={"coverage": assessment.coverage},
        )
    
    # Above acceptance threshold → ACCEPT and continue
    return ValidationResult(
        stage=stage,
        passed=True,
        outcome="accept",
        details=f"extraction coverage {coverage_pct:.1f}% passed the coverage gate",
        data={
            "coverage": assessment.coverage,
            "acceptance_threshold": thresholds.confidence_acceptance_threshold,
        },
    )


def prescreen(
    document: ExtractedDocument, thresholds: ThresholdConfig
) -> PrescreenResult:
    """Validate the fields that ARE present before calling the Deduction Service.

    Vendor/PO values that are absent are left for the Deduction Service to resolve;
    values that are present but invalid reject the invoice outright.
    """
    vendor: Optional[VendorRecord] = None
    po_context: Optional[dict[str, Any]] = None

    if document.vendor_name or document.gst_number or document.vendor_email:
        vendor = _match_vendor(document, thresholds)
        if vendor is None:
            return PrescreenResult(
                outcome="reject",
                details=(
                    "vendor details are present on the invoice but do not match any "
                    "approved vendor record"
                ),
            )
    if document.po_number:
        po = po_repository.get_po_by_number(document.po_number)
        if po is None:
            return PrescreenResult(
                outcome="reject",
                details=f"PO '{document.po_number}' referenced by the invoice does not exist",
            )
        if po.status not in thresholds.po_eligible_statuses:
            return PrescreenResult(
                outcome="reject",
                details=(
                    f"PO '{po.po_number}' status '{po.status}' is not eligible for invoicing"
                ),
            )
        po_context = po_repository.po_context_payload(po)

    return PrescreenResult(
        outcome="accept",
        details="pre-screening passed for the fields present on the invoice",
        vendor=vendor.model_dump(mode="json") if vendor else None,
        po_context=po_context,
    )


def _match_vendor(
    document: ExtractedDocument, thresholds: ThresholdConfig
) -> Optional[VendorRecord]:
    if document.gst_number:
        vendor = vendor_repository.get_vendor_by_gstin(document.gst_number)
        if vendor is not None:
            return vendor
    if document.vendor_email:
        # Normalize extracted email to lowercase for case-insensitive matching
        vendor = vendor_repository.get_vendor_by_email(document.vendor_email.lower())
        if vendor is not None:
            return vendor
    if document.vendor_name:
        return vendor_repository.find_vendor_by_name_fuzzy(
            document.vendor_name, threshold=thresholds.vendor_name_similarity_threshold
        )
    return None


# --- Approval Layer stages 1–6 ---


def validate_vendor(
    document: ExtractedDocument, thresholds: ThresholdConfig
) -> ValidationResult:
    """Stage 1 — verify extracted vendor details match approved vendor records."""
    stage = ApprovalStage.VENDOR_VALIDATION.value
    vendor_name = document.vendor_name
    if not vendor_name:
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details="vendor name not extracted",
        )

    vendor = _match_vendor(document, thresholds)
    if vendor is None:
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details=f"vendor '{vendor_name}' not found in approved vendor records",
        )

    mismatches: list[str] = []
    if document.gst_number and vendor.gst_number and document.gst_number != vendor.gst_number:
        mismatches.append(
            f"GSTIN mismatch: extracted '{document.gst_number}' vs record '{vendor.gst_number}'"
        )
    similarity = difflib.SequenceMatcher(
        None, vendor_name.lower(), vendor.vendor_name.lower()
    ).ratio()
    if similarity < thresholds.vendor_name_similarity_threshold:
        mismatches.append(
            f"vendor name mismatch: extracted '{vendor_name}' vs record "
            f"'{vendor.vendor_name}' (similarity {similarity:.0%})"
        )
    if document.vendor_email and vendor.email and document.vendor_email.lower() != vendor.email.lower():
        mismatches.append(
            f"email mismatch: extracted '{document.vendor_email}' vs record '{vendor.email}'"
        )
    if mismatches:
        logger.warning("VENDOR_VALIDATION — mismatch for '%s': %s", vendor_name, "; ".join(mismatches))
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details="; ".join(mismatches),
            data={"vendor_id": vendor.vendor_id, "vendor_name": vendor.vendor_name},
        )

    logger.info("VENDOR_VALIDATION — vendor '%s' (id=%s) verified", vendor.vendor_name, vendor.vendor_id)
    return ValidationResult(
        stage=stage, passed=True, outcome="accept",
        details=f"vendor '{vendor.vendor_name}' verified successfully",
        data={"vendor_id": vendor.vendor_id, "vendor_name": vendor.vendor_name},
    )


def validate_invoice_header(    document: ExtractedDocument,
    *,
    vendor_id: str,
    request_id: str,
) -> ValidationResult:
    """Stage 2 — header completeness plus per-vendor invoice number uniqueness."""
    stage = ApprovalStage.INVOICE_VALIDATION.value
    if not document.invoice_number or not str(document.invoice_number).strip():
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details="invoice number is missing",
        )
    if not document.due_date:
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details="due date is missing",
        )
    duplicate = invoice_repository.find_by_vendor_and_invoice_number(
        vendor_id, str(document.invoice_number)
    )
    if duplicate is not None and duplicate.invoice_id:
        return ValidationResult(
            stage=stage, passed=False, outcome="reject",
            details=(
                f"invoice {document.invoice_number} has already been processed for vendor "
                f"{vendor_id} (duplicate)"
            ),
            data={"duplicate_invoice_id": duplicate.invoice_id},
        )
    _ = request_id  # request-scoped duplicates are indistinguishable post-approval by design
    logger.info(
        "INVOICE_VALIDATION — passed | invoice_number=%s vendor_id=%s due_date=%s",
        document.invoice_number, vendor_id, document.due_date,
    )
    return ValidationResult(
        stage=stage, passed=True, outcome="accept",
        details="invoice validation passed",
    )


async def validate_items(
    document: ExtractedDocument,
    po_items: list[POItemRecord],
    *,
    thresholds: ThresholdConfig,
    groq: Optional[GroqClient] = None,
) -> tuple[ValidationResult, list[dict[str, Any]]]:
    """Stage 3 — batch match all invoice items to PO items; verify quantities; allow partial invoices.
    
    Calls the LLM once to match all invoice items against all PO items (DESIGN §5.2).
    Then validates quantities against outstanding amounts.
    """
    stage = ApprovalStage.ITEM_VALIDATION.value
    if not document.items:
        return (
            ValidationResult(
                stage=stage, passed=False, outcome="human_review",
                details="invoice has no line items",
            ),
            [],
        )
    if not po_items:
        return (
            ValidationResult(
                stage=stage, passed=False, outcome="human_review",
                details="purchase order has no line items to match against",
            ),
            [],
        )

    # Batch LLM matching: compare all invoice items against all PO items in one call
    batch_match_result = await _batch_match_items(
        document.items, po_items, thresholds=thresholds, groq=groq
    )

    if not batch_match_result.get("product_description_match"):
        unmatched_po = batch_match_result.get("unmatched_po_products", [])
        additional_inv = batch_match_result.get("additional_invoice_products", [])
        details_parts = []
        if unmatched_po:
            details_parts.append(
                f"unmatched PO items: {', '.join(p.get('po_product_description', 'unknown') for p in unmatched_po)}"
            )
        if additional_inv:
            details_parts.append(
                f"invoice-only items: {', '.join(p.get('invoice_product_description', 'unknown') for p in additional_inv)}"
            )
        return (
            ValidationResult(
                stage=stage, passed=False, outcome="reject",
                details=" | ".join(details_parts) if details_parts else "product descriptions do not match",
            ),
            [],
        )

    # Product descriptions match; now verify quantities against PO outstanding amounts
    matched_products = batch_match_result.get("matched_products", [])
    po_by_desc: dict[str, POItemRecord] = {item.item_description or "": item for item in po_items}
    
    matched: list[dict[str, Any]] = []
    quantity_violations: list[dict[str, Any]] = []

    for match_pair in matched_products:
        po_desc = match_pair.get("po_product_description")
        po_item = po_by_desc.get(po_desc)
        
        if po_item is None:
            # Find by partial match if exact lookup fails
            po_item = next(
                (item for item in po_items if item.item_description == po_desc),
                None
            )
        
        if po_item is None:
            logger.warning("PO item not found for description: %s", po_desc)
            continue

        # Find matching invoice item by description
        inv_item = next(
            (item for item in document.items if item.description == match_pair.get("invoice_product_description")),
            None
        )
        
        if inv_item is None:
            logger.warning("Invoice item not found for description: %s", match_pair.get("invoice_product_description"))
            continue

        invoice_qty = _decimal(inv_item.quantity) or Decimal("0")
        remaining_qty = Decimal(str(po_item.outstanding_quantity))
        
        if invoice_qty > remaining_qty:
            quantity_violations.append(
                {
                    "item": inv_item.description,
                    "invoiced": float(invoice_qty),
                    "po_remaining": float(remaining_qty),
                }
            )
            continue

        matched.append(
            {
                "invoice_item": inv_item.model_dump(mode="json"),
                "po_item": po_item.model_dump(mode="json"),
            }
        )

    if quantity_violations:
        logger.warning("ITEM_VALIDATION — quantity violations: %s", quantity_violations)
        return (
            ValidationResult(
                stage=stage, passed=False, outcome="reject",
                details=f"invoice quantity exceeds PO remaining quantity: {quantity_violations}",
            ),
            matched,
        )

    logger.info("ITEM_VALIDATION — passed | %d items matched", len(matched))
    return (
        ValidationResult(
            stage=stage, passed=True, outcome="accept",
            details=f"item validation passed ({len(matched)} items matched, descriptions matched)",
            data={"matched_items": matched},
        ),
        matched,
    )


async def _batch_match_items(
    invoice_items: list[Any],
    po_items: list[POItemRecord],
    *,
    thresholds: ThresholdConfig,
    groq: Optional[GroqClient],
) -> dict[str, Any]:
    """Batch match all invoice items against all PO items in a single LLM call.
    
    Returns the full matching result with product_description_match flag,
    matched pairs, unmatched PO items, and additional invoice items.
    """
    if not thresholds.llm_item_matching_enabled or groq is None:
        # Fallback: use similarity matching for each invoice item
        return _batch_similarity_match(invoice_items, po_items, thresholds)
    
    try:
        return await _batch_llm_match(invoice_items, po_items, groq)
    except Exception as e:  # noqa: BLE001
        logger.warning("Batch LLM item matching failed; falling back to similarity matching: %s", e)
        return _batch_similarity_match(invoice_items, po_items, thresholds)


async def _batch_llm_match(
    invoice_items: list[Any],
    po_items: list[POItemRecord],
    groq: GroqClient,
) -> dict[str, Any]:
    """Call LLM for batch item matching using the item_matching prompt."""
    # Build the prompt context with all items
    po_descriptions = [item.item_description for item in po_items]
    invoice_descriptions = [item.description for item in invoice_items]
    
    prompt_template = load_prompt("item_matching")
    
    # Create context section showing both PO and invoice items
    po_list = "\n".join(f"{i+1}. {desc}" for i, desc in enumerate(po_descriptions))
    inv_list = "\n".join(f"{i+1}. {desc}" for i, desc in enumerate(invoice_descriptions))
    
    prompt = f"""{prompt_template}

PO PRODUCTS:
{po_list}

INVOICE PRODUCTS:
{inv_list}"""
    
    completion = await groq.complete(
        messages=[{"role": "user", "content": prompt}]
    )
    cleaned = _JSON_FENCE.sub("", (completion.content or "").strip()).strip()
    result = json.loads(cleaned)
    return result


def _batch_similarity_match(
    invoice_items: list[Any],
    po_items: list[POItemRecord],
    thresholds: ThresholdConfig,
) -> dict[str, Any]:
    """Fallback similarity-based batch matching when LLM is unavailable."""
    matched_products: list[dict[str, Any]] = []
    matched_po_indices: set[int] = set()
    matched_inv_indices: set[int] = set()
    
    threshold = min(0.60, thresholds.vendor_name_similarity_threshold)
    
    for inv_idx, inv_item in enumerate(invoice_items):
        inv_desc = (inv_item.description or "").strip().lower()
        best_po_idx = -1
        best_score = 0.0
        
        for po_idx, po_item in enumerate(po_items):
            if po_idx in matched_po_indices:
                continue
            po_desc = (po_item.item_description or "").strip().lower()
            score = difflib.SequenceMatcher(None, inv_desc, po_desc).ratio()
            if score > best_score:
                best_po_idx, best_score = po_idx, score
        
        if best_score >= threshold:
            matched_products.append({
                "po_product_description": po_items[best_po_idx].item_description,
                "invoice_product_description": invoice_items[inv_idx].description,
                "match": True,
            })
            matched_po_indices.add(best_po_idx)
            matched_inv_indices.add(inv_idx)
    
    unmatched_po = [
        {"po_product_description": po_items[i].item_description}
        for i in range(len(po_items))
        if i not in matched_po_indices
    ]
    
    additional_inv = [
        {"invoice_product_description": invoice_items[i].description}
        for i in range(len(invoice_items))
        if i not in matched_inv_indices
    ]
    
    return {
        "product_description_match": len(unmatched_po) == 0 and len(additional_inv) == 0,
        "remaining_product_count": len(unmatched_po),
        "matched_products": matched_products,
        "unmatched_po_products": unmatched_po,
        "additional_invoice_products": additional_inv,
    }


async def _match_po_item(
    inv_item: Any,
    available: Iterable[POItemRecord],
    *,
    thresholds: ThresholdConfig,
    groq: Optional[GroqClient],
) -> Optional[POItemRecord]:
    candidates = list(available)
    description = inv_item.description or ""
    if thresholds.llm_item_matching_enabled and groq is not None:
        try:
            return await _llm_match(description, candidates, groq)
        except Exception:  # noqa: BLE001 — fall back to similarity matching on LLM failure
            logger.warning("LLM item matching failed; falling back to similarity matching")
    return _similarity_match(description, candidates, thresholds)


def _similarity_match(
    description: str, candidates: list[POItemRecord], thresholds: ThresholdConfig
) -> Optional[POItemRecord]:
    needle = (description or "").strip().lower()
    best: Optional[POItemRecord] = None
    best_score = 0.0
    for candidate in candidates:
        score = difflib.SequenceMatcher(
            None, needle, (candidate.item_description or "").strip().lower()
        ).ratio()
        if score > best_score:
            best, best_score = candidate, score
    threshold = min(0.60, thresholds.vendor_name_similarity_threshold)
    return best if best is not None and best_score >= threshold else None


async def _llm_match(
    description: str, candidates: list[POItemRecord], groq: GroqClient
) -> Optional[POItemRecord]:
    prompt = load_prompt("item_matching").replace(
        "{{invoice_item}}", description
    ).replace(
        "{{po_items}}",
        json.dumps(
            [
                {
                    "po_item_id": item.po_item_id,
                    "description": item.item_description,
                    "quantity": item.quantity,
                    "unit_price": item.unit_price,
                }
                for item in candidates
            ],
            indent=2,
        ),
    )
    completion = await groq.complete(
        messages=[{"role": "user", "content": prompt}]
    )
    cleaned = _JSON_FENCE.sub("", (completion.content or "").strip()).strip()
    payload = json.loads(cleaned)
    if not payload.get("match"):
        return None
    po_item_id = payload.get("po_item_id")
    return next((item for item in candidates if item.po_item_id == po_item_id), None)


def validate_total_amount(
    document: ExtractedDocument,
    po_context: dict[str, Any],
    matched_items: list[dict[str, Any]],
    thresholds: ThresholdConfig,
) -> ValidationResult:
    """Stage 4 — total amount validation using matched items and PO context.
    
    Financial Basis: Line-items only (subtotal + tax from matched items and PO tax rate)
    
    INCLUDED IN VALIDATION:
    - Subtotal: sum of (unit_price × quantity) from matched PO items
    - Tax: calculated using PO's tax rate applied to subtotal
    
    INCLUDED IN OUTPUT (for informational purposes only, NOT for validation):
    - Discount: extracted discount_amount
    - Freight: extracted freight_charge
    - Miscellaneous: extracted miscellaneous_charges
    
    Variance interpretation:
    - ≤1%: Rounding differences (ACCEPT)
    - 1-3%: Possible discounts or charges not in PO (HUMAN_REVIEW)
    - >3%: Pricing error or significant variance (REJECT)
    """
    stage = ApprovalStage.TOTAL_AMOUNT_VALIDATION.value
    
    # Extract invoice financial values
    invoice_total = _decimal(document.total_amount)
    invoice_subtotal = _decimal(document.subtotal)
    invoice_tax = _decimal(document.tax_amount)
    
    # Extract ancillary charges (for output only, not for validation)
    discount_amount = abs(_decimal(getattr(document, "discount_amount", None)) or Decimal("0"))
    freight_charge = _decimal(getattr(document, "freight_charge", None)) or Decimal("0")
    miscellaneous_charges = _decimal(getattr(document, "miscellaneous_charges", None)) or Decimal("0")
    
    ancillary_charges = {
        "discount_amount": float(discount_amount),
        "freight_charge": float(freight_charge),
        "miscellaneous_charges": float(miscellaneous_charges),
    }
    
    # If invoice has no total_amount, cannot validate
    if invoice_total is None:
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details="invoice total amount is missing",
        )
    
    if invoice_total <= 0:
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details=f"invoice total amount is invalid or zero: {float(invoice_total)}",
        )
    
    # Calculate expected subtotal from matched items
    expected_subtotal = Decimal("0")
    for match in matched_items:
        po_item = match.get("po_item") or {}
        inv_item = match.get("invoice_item") or {}
        unit_price = _decimal(po_item.get("unit_price")) or _decimal(
            inv_item.get("unit_price")
        ) or Decimal("0")
        quantity = _decimal(inv_item.get("quantity")) or Decimal("0")
        expected_subtotal += unit_price * quantity
    
    if expected_subtotal <= 0:
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details="expected subtotal from matched items is zero or invalid",
        )
    
    # Get PO's tax rate and tax amount as reference
    po_tax_rate = _decimal(po_context.get("tax_rate")) or Decimal("0")
    po_tax_amount = _decimal(po_context.get("tax_amount")) or Decimal("0")  # Reference tax amount from PO
    
    # Calculate expected tax using PO tax rate
    expected_tax = expected_subtotal * (po_tax_rate / Decimal("100"))
    expected_total = expected_subtotal + expected_tax
    
    # Scenario 1: Invoice has total_amount only (no subtotal/tax breakdown)
    if invoice_subtotal is None and invoice_tax is None:
        # Apply discount to expected total if present (discount is already negative, so ADD it)
        expected_total_with_adjustments = expected_total + discount_amount
        
        # Simply compare invoice_total vs expected_total (from matched items + PO tax rate + discount)
        variance_amount = abs(invoice_total - expected_total_with_adjustments)
        variance_percent = (variance_amount / expected_total_with_adjustments * Decimal("100")) if expected_total_with_adjustments > 0 else Decimal("0")
        
        # Determine variance interpretation
        variance_note = _interpret_variance(variance_percent)
        
        data = {
            "comparison_basis": "line_items_plus_tax",
            "included_in_validation": ["matched_items_subtotal", "po_tax_rate"],
            "included_in_output_only": ["discount_amount", "freight_charge", "miscellaneous_charges"],
            "invoice_total": float(invoice_total),
            "expected_subtotal": float(expected_subtotal),
            "expected_tax": float(expected_tax),
            "expected_total": float(expected_total),
            "po_tax_rate": float(po_tax_rate),
            "variance_amount": float(variance_amount),
            "variance_percent": float(variance_percent),
            "variance_note": variance_note,
            "ancillary_charges": ancillary_charges,
            "has_ancillary_charges": any([discount_amount > 0, freight_charge > 0, miscellaneous_charges > 0]),
            "approval_note": (
                f"Total validated (subtotal + tax only). Expected: {float(expected_total)}. "
                f"Variance: {float(variance_percent):.2f}%. "
                f"Note: Discount and other ancillary charges are extracted but NOT included in validation."
            ),
        }
        
        if variance_percent <= Decimal(str(thresholds.variance_acceptance_threshold)):
            return ValidationResult(
                stage=stage, passed=True, outcome="accept",
                details=f"total amount validation passed (variance: {float(variance_percent):.2f}%; {variance_note})",
                data=data,
            )
        
        if variance_percent <= Decimal(str(thresholds.variance_rejection_threshold)):
            return ValidationResult(
                stage=stage, passed=False, outcome="human_review",
                details=f"total amount in review band (variance: {float(variance_percent):.2f}%; {variance_note}; possible discounts, freight, or adjustments)",
                data=data,
            )
        
        return ValidationResult(
            stage=stage, passed=False, outcome="reject",
            details=f"total amount exceeds rejection threshold (variance: {float(variance_percent):.2f}%; likely pricing error)",
            data=data,
        )
    
    # Scenario 2: Invoice has subtotal + tax separately
    if invoice_subtotal is not None and invoice_tax is not None:
        # Validate subtotal matches expected subtotal
        subtotal_variance = abs(invoice_subtotal - expected_subtotal)
        subtotal_variance_percent = (subtotal_variance / expected_subtotal * Decimal("100")) if expected_subtotal > 0 else Decimal("0")
        
        # Validate tax matches expected tax
        tax_variance = abs(invoice_tax - expected_tax)
        tax_variance_percent = (tax_variance / expected_tax * Decimal("100")) if expected_tax > 0 else Decimal("0")
        
        # Calculate total from components
        calculated_total = invoice_subtotal + invoice_tax
        
        # Validate calculated total matches invoice total (if provided)
        total_mismatch = False
        total_variance = Decimal("0")
        if invoice_total != calculated_total:
            total_mismatch = True
            total_variance = abs(invoice_total - calculated_total)
        
        subtotal_note = _interpret_variance(subtotal_variance_percent)
        tax_note = _interpret_variance(tax_variance_percent)
        
        # Check for rounding differences: if invoice tax matches PO's reference tax amount, it's acceptable
        is_rounding_difference = False
        if po_tax_amount > 0 and invoice_tax:
            rounding_variance = abs(invoice_tax - po_tax_amount)
            if rounding_variance <= Decimal("0.01"):  # Allow 0.01 difference for rounding
                is_rounding_difference = True
                logger.info(
                    "TOTAL_AMOUNT_VALIDATION — Rounding difference detected: invoice_tax=%s matches PO_tax=%s (variance=%s)",
                    float(invoice_tax), float(po_tax_amount), float(rounding_variance)
                )
        
        # Build ancillary charges summary for output
        has_ancillary = any([discount_amount > 0, freight_charge > 0, miscellaneous_charges > 0])
        ancillary_summary = ""
        if has_ancillary:
            ancillary_parts = []
            if discount_amount > 0:
                ancillary_parts.append(f"discount: {float(discount_amount)}")
            if freight_charge > 0:
                ancillary_parts.append(f"freight: {float(freight_charge)}")
            if miscellaneous_charges > 0:
                ancillary_parts.append(f"miscellaneous: {float(miscellaneous_charges)}")
            ancillary_summary = "; ".join(ancillary_parts)
        
        data = {
            "comparison_basis": "line_items_plus_tax_with_breakdown",
            "included_in_validation": ["invoice_subtotal", "invoice_tax", "po_tax_rate"],
            "included_in_output_only": ["discount_amount", "freight_charge", "miscellaneous_charges"],
            "invoice_subtotal": float(invoice_subtotal),
            "invoice_tax": float(invoice_tax),
            "invoice_total": float(invoice_total),
            "expected_subtotal": float(expected_subtotal),
            "expected_tax": float(expected_tax),
            "calculated_total": float(calculated_total),
            "subtotal_variance_percent": float(subtotal_variance_percent),
            "subtotal_variance_note": subtotal_note,
            "tax_variance_percent": float(tax_variance_percent),
            "tax_variance_note": tax_note,
            "total_mismatch": total_mismatch,
            "total_variance": float(total_variance) if total_mismatch else 0.0,
            "ancillary_charges": ancillary_charges,
            "has_ancillary_charges": any([discount_amount > 0, freight_charge > 0, miscellaneous_charges > 0]),
            "approval_note": (
                f"Total validated (subtotal + tax only). Expected: {float(expected_total)}. "
                f"Subtotal variance: {float(subtotal_variance_percent):.2f}% {subtotal_note}. "
                f"Tax variance: {float(tax_variance_percent):.2f}% {tax_note}. "
                f"Note: Discount and other ancillary charges are extracted but NOT included in validation."
            ),
        }
        
        # Check for inconsistency: invoice total doesn't equal subtotal + tax
        if total_mismatch:
            # If we detected a rounding difference (invoice tax matches PO reference tax), allow it
            if is_rounding_difference:
                logger.info(
                    "TOTAL_AMOUNT_VALIDATION — Accepting due to rounding difference: invoice_total=%s expected=%s variance=%s",
                    float(invoice_total), float(expected_total), float(total_variance)
                )
                return ValidationResult(
                    stage=stage, passed=True, outcome="accept",
                    details=f"total amount validation passed (rounding difference accepted: invoice_tax {float(invoice_tax)} matches PO_tax {float(po_tax_amount)})",
                    data=data,
                )
            
            # Calculate variance percentage for the total mismatch
            total_variance_percent = (total_variance / expected_total * Decimal("100")) if expected_total > 0 else Decimal("0")
            
            logger.info(
                "TOTAL_AMOUNT_MISMATCH — total=%s expected=%s variance=%s (%.2f%%)",
                float(invoice_total), float(expected_total), float(total_variance), float(total_variance_percent)
            )
            
            # Apply variance thresholds instead of automatic human_review
            if total_variance_percent <= Decimal(str(thresholds.variance_acceptance_threshold)):
                # Within acceptance threshold - allow small variances
                return ValidationResult(
                    stage=stage, passed=True, outcome="accept",
                    details=f"total amount validation passed (total mismatch allowed: variance {float(total_variance_percent):.2f}%)",
                    data=data,
                )
            
            if total_variance_percent <= Decimal(str(thresholds.variance_rejection_threshold)):
                # In review band
                return ValidationResult(
                    stage=stage, passed=False, outcome="human_review",
                    details=f"invoice total ({float(invoice_total)}) does not equal subtotal ({float(invoice_subtotal)}) + tax ({float(invoice_tax)}) = {float(expected_total)}; variance of {float(total_variance)} ({float(total_variance_percent):.2f}%)",
                    data=data,
                )
            
            # Exceeds rejection threshold
            return ValidationResult(
                stage=stage, passed=False, outcome="reject",
                details=f"invoice total exceeds acceptance threshold (variance {float(total_variance_percent):.2f}% > {float(thresholds.variance_rejection_threshold)}%)",
                data=data,
            )
        
        # Both subtotal and tax must be within acceptance threshold
        if (subtotal_variance_percent <= Decimal(str(thresholds.variance_acceptance_threshold)) and
            tax_variance_percent <= Decimal(str(thresholds.variance_acceptance_threshold))):
            return ValidationResult(
                stage=stage, passed=True, outcome="accept",
                details=f"total amount validation passed (subtotal: {float(subtotal_variance_percent):.2f}% {subtotal_note}; tax: {float(tax_variance_percent):.2f}% {tax_note})",
                data=data,
            )
        
        # Either subtotal or tax in review band
        if (subtotal_variance_percent <= Decimal(str(thresholds.variance_rejection_threshold)) and
            tax_variance_percent <= Decimal(str(thresholds.variance_rejection_threshold))):
            return ValidationResult(
                stage=stage, passed=False, outcome="human_review",
                details=f"total amount in review band (subtotal: {float(subtotal_variance_percent):.2f}% {subtotal_note}; tax: {float(tax_variance_percent):.2f}% {tax_note})",
                data=data,
            )
        
        # Either subtotal or tax exceeds rejection threshold
        return ValidationResult(
            stage=stage, passed=False, outcome="reject",
            details=f"total amount exceeds rejection threshold (subtotal: {float(subtotal_variance_percent):.2f}% {subtotal_note}; tax: {float(tax_variance_percent):.2f}% {tax_note})",
            data=data,
        )
    
    # Scenario 3: Invoice has total_amount + at least one of (subtotal or tax)
    # Validate the total and check consistency
    calculated_total = Decimal("0")
    if invoice_subtotal is not None:
        calculated_total = invoice_subtotal
        if invoice_tax is not None:
            calculated_total += invoice_tax
    elif invoice_tax is not None:
        calculated_total = expected_subtotal + invoice_tax
    
    # If calculated_total != invoice_total, there's inconsistency
    if calculated_total > 0 and invoice_total != calculated_total:
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details=f"invoice total ({float(invoice_total)}) does not match calculated total from components ({float(calculated_total)})",
            data={
                "comparison_basis": "line_items_plus_tax_partial",
                "included_in_comparison": ["matched_items", "po_tax_rate"],
                "excluded_from_comparison": ["discounts", "freight", "handling_fees", "miscellaneous_charges"],
                "invoice_total": float(invoice_total),
                "calculated_total": float(calculated_total),
                "invoice_subtotal": float(invoice_subtotal) if invoice_subtotal else None,
                "invoice_tax": float(invoice_tax) if invoice_tax else None,
            },
        )
    
    # Compare against expected total
    variance_amount = abs(invoice_total - expected_total)
    variance_percent = (variance_amount / expected_total * Decimal("100")) if expected_total > 0 else Decimal("0")
    
    variance_note = _interpret_variance(variance_percent)
    
    data = {
        "comparison_basis": "line_items_plus_tax_with_partial_components",
        "included_in_comparison": ["matched_items_subtotal", "po_tax_rate"],
        "excluded_from_comparison": ["discounts", "freight", "handling_fees", "miscellaneous_charges"],
        "invoice_total": float(invoice_total),
        "invoice_subtotal": float(invoice_subtotal) if invoice_subtotal else None,
        "invoice_tax": float(invoice_tax) if invoice_tax else None,
        "expected_subtotal": float(expected_subtotal),
        "expected_tax": float(expected_tax),
        "expected_total": float(expected_total),
        "variance_percent": float(variance_percent),
        "variance_amount": float(variance_amount),
        "variance_note": variance_note,
    }
    
    if variance_percent <= Decimal(str(thresholds.variance_acceptance_threshold)):
        return ValidationResult(
            stage=stage, passed=True, outcome="accept",
            details=f"total amount validation passed (variance: {float(variance_percent):.2f}%; {variance_note})",
            data=data,
        )
    
    if variance_percent <= Decimal(str(thresholds.variance_rejection_threshold)):
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details=f"total amount in review band (variance: {float(variance_percent):.2f}%; {variance_note}; check for discounts or charges)",
            data=data,
        )
    
    return ValidationResult(
        stage=stage, passed=False, outcome="reject",
        details=f"total amount exceeds rejection threshold (variance: {float(variance_percent):.2f}%)",
        data=data,
    )


def _interpret_variance(variance_percent: Decimal) -> str:
    """Interpret variance percentage and provide context."""
    if variance_percent <= Decimal("1"):
        return "rounding difference"
    elif variance_percent <= Decimal("3"):
        return "possible discounts or charges"
    else:
        return "likely pricing error"


def validate_tax(
    document: ExtractedDocument,
    po_context: dict[str, Any],
    matched_items: list[dict[str, Any]],
    thresholds: ThresholdConfig,
) -> ValidationResult:
    """Stage 5 — tax validation against the reference tax rate from PO.
    
    Handles three invoice scenarios:
    1. Invoice has tax_rate only → calculate expected tax from matched items
    2. Invoice has tax_amount only → extract/infer from matched items
    3. Invoice has both tax_rate and tax_amount → validate consistency
    """
    stage = ApprovalStage.TAX_VALIDATION.value
    
    # Extract invoice tax values
    invoice_tax_rate = _decimal(document.tax_rate)
    invoice_tax_amount = _decimal(document.tax_amount)
    
    # If invoice has neither tax_rate nor tax_amount, cannot validate
    if invoice_tax_rate is None and invoice_tax_amount is None:
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details="invoice has no tax rate or tax amount for validation",
        )
    
    # Get PO's tax rate as reference
    po_tax_rate = _decimal(po_context.get("tax_rate"))
    if po_tax_rate is None:
        return ValidationResult(
            stage=stage, passed=False, outcome="human_review",
            details="PO tax rate not available for validation",
        )
    
    # Calculate taxable amount from matched items
    taxable_amount = Decimal("0")
    for match in matched_items:
        po_item = match.get("po_item") or {}
        inv_item = match.get("invoice_item") or {}
        unit_price = _decimal(po_item.get("unit_price")) or _decimal(
            inv_item.get("unit_price")
        ) or Decimal("0")
        quantity = _decimal(inv_item.get("quantity")) or Decimal("0")
        taxable_amount += unit_price * quantity
    
    # Calculate expected tax from PO rate
    expected_tax = taxable_amount * (po_tax_rate / Decimal("100"))
    
    # Scenario 1: Invoice has tax_rate but no tax_amount
    if invoice_tax_rate is not None and invoice_tax_amount is None:
        # Validate invoice tax_rate matches PO tax_rate
        if invoice_tax_rate == po_tax_rate:
            return ValidationResult(
                stage=stage, passed=True, outcome="accept",
                details=f"tax rate validation passed (invoice rate {float(invoice_tax_rate)}% matches PO rate {float(po_tax_rate)}%)",
                data={
                    "invoice_tax_rate": float(invoice_tax_rate),
                    "po_tax_rate": float(po_tax_rate),
                    "expected_tax_amount": float(expected_tax),
                    "taxable_amount": float(taxable_amount),
                },
            )
        else:
            return ValidationResult(
                stage=stage, passed=False, outcome="human_review",
                details=f"invoice tax rate {float(invoice_tax_rate)}% differs from PO rate {float(po_tax_rate)}%",
                data={
                    "invoice_tax_rate": float(invoice_tax_rate),
                    "po_tax_rate": float(po_tax_rate),
                },
            )
    
    # Scenario 2: Invoice has tax_amount but no tax_rate
    if invoice_tax_amount is not None and invoice_tax_rate is None:
        # Compare invoice tax_amount against expected tax from PO rate
        if invoice_tax_amount < 0:
            return ValidationResult(
                stage=stage, passed=False, outcome="human_review",
                details=f"invoice tax amount is negative: {float(invoice_tax_amount)}",
            )
        
        variance_amount = abs(invoice_tax_amount - expected_tax)
        variance_percent = (variance_amount / expected_tax * Decimal("100")) if expected_tax != 0 else Decimal("0")
        
        data = {
            "invoice_tax_amount": float(invoice_tax_amount),
            "expected_tax_amount": float(expected_tax),
            "variance_amount": float(variance_amount),
            "variance_percent": float(variance_percent),
            "po_tax_rate": float(po_tax_rate),
            "taxable_amount": float(taxable_amount),
        }
        
        if variance_percent <= Decimal(str(thresholds.tax_acceptance_threshold)):
            return ValidationResult(
                stage=stage, passed=True, outcome="accept",
                details=f"tax amount validation passed (variance: {float(variance_percent):.2f}%)",
                data=data,
            )
        
        if variance_percent <= Decimal(str(thresholds.tax_rejection_threshold)):
            return ValidationResult(
                stage=stage, passed=False, outcome="human_review",
                details=f"tax amount variance in review band ({float(variance_percent):.2f}%; exceeds {thresholds.tax_acceptance_threshold}% threshold)",
                data=data,
            )
        
        return ValidationResult(
            stage=stage, passed=False, outcome="reject",
            details=f"tax amount variance exceeds rejection threshold ({float(variance_percent):.2f}%)",
            data=data,
        )
    
    # Scenario 3: Invoice has both tax_rate and tax_amount
    if invoice_tax_rate is not None and invoice_tax_amount is not None:
        # Validate tax_rate matches PO
        if invoice_tax_rate != po_tax_rate:
            return ValidationResult(
                stage=stage, passed=False, outcome="human_review",
                details=f"invoice tax rate {float(invoice_tax_rate)}% differs from PO rate {float(po_tax_rate)}%",
                data={
                    "invoice_tax_rate": float(invoice_tax_rate),
                    "po_tax_rate": float(po_tax_rate),
                    "invoice_tax_amount": float(invoice_tax_amount),
                },
            )
        
        # Validate tax_amount consistency with tax_rate and taxable_amount
        if invoice_tax_amount < 0:
            return ValidationResult(
                stage=stage, passed=False, outcome="human_review",
                details=f"invoice tax amount is negative: {float(invoice_tax_amount)}",
            )
        
        variance_amount = abs(invoice_tax_amount - expected_tax)
        variance_percent = (variance_amount / expected_tax * Decimal("100")) if expected_tax != 0 else Decimal("0")
        
        data = {
            "invoice_tax_rate": float(invoice_tax_rate),
            "invoice_tax_amount": float(invoice_tax_amount),
            "expected_tax_amount": float(expected_tax),
            "po_tax_rate": float(po_tax_rate),
            "variance_amount": float(variance_amount),
            "variance_percent": float(variance_percent),
            "taxable_amount": float(taxable_amount),
        }
        
        if variance_percent <= Decimal(str(thresholds.tax_acceptance_threshold)):
            return ValidationResult(
                stage=stage, passed=True, outcome="accept",
                details=f"tax validation passed (rate matches PO; amount variance: {float(variance_percent):.2f}%)",
                data=data,
            )
        
        if variance_percent <= Decimal(str(thresholds.tax_rejection_threshold)):
            return ValidationResult(
                stage=stage, passed=False, outcome="human_review",
                details=f"tax variance in review band ({float(variance_percent):.2f}%; exceeds {thresholds.tax_acceptance_threshold}% threshold)",
                data=data,
            )
        
        return ValidationResult(
            stage=stage, passed=False, outcome="reject",
            details=f"tax variance exceeds rejection threshold ({float(variance_percent):.2f}%)",
            data=data,
        )


def final_approval(results: list[ValidationResult]) -> tuple[str, str]:
    """Stage 6 — aggregate stage outcomes into the final decision."""
    rejections = [result for result in results if result.outcome == "reject"]
    reviews = [result for result in results if result.outcome == "human_review"]
    if rejections:
        return (
            "rejected",
            "Invoice rejected due to: " + "; ".join(result.details for result in rejections),
        )
    if reviews:
        return (
            "human_review",
            "Invoice requires human review: " + "; ".join(result.details for result in reviews),
        )
    return "approved", "Invoice passed all validations"

