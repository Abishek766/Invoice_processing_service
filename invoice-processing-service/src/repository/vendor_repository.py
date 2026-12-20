"""Vendor data access — reads from vendors.json (same file as the Deduction Service)."""

from __future__ import annotations

import logging
from difflib import SequenceMatcher
from typing import Any, Optional

from src.repository import read_json_array
from src.schemas.records import VendorRecord

logger = logging.getLogger(__name__)


def _rows() -> list[dict[str, Any]]:
    return read_json_array("vendors.json")


def get_all_vendors() -> list[VendorRecord]:
    return [VendorRecord(**row) for row in _rows()]


def get_vendor_by_id(vendor_id: str) -> Optional[VendorRecord]:
    for row in _rows():
        if row.get("vendor_id") == vendor_id:
            return VendorRecord(**row)
    return None


def get_vendor_by_gstin(gst_number: str) -> Optional[VendorRecord]:
    needle = (gst_number or "").strip().upper()
    for row in _rows():
        gst = row.get("gst_number")
        if gst and gst.strip().upper() == needle:
            return VendorRecord(**row)
    return None


def get_vendor_by_email(email: str) -> Optional[VendorRecord]:
    needle = (email or "").strip().lower()
    for row in _rows():
        vendor = VendorRecord(**row)
        if vendor.email and vendor.email.strip().lower() == needle:
            return vendor
    return None


def find_vendor_by_name_fuzzy(name: str, threshold: float = 0.80) -> Optional[VendorRecord]:
    needle = (name or "").strip().lower()
    best: Optional[VendorRecord] = None
    best_score = 0.0
    for row in _rows():
        vendor = VendorRecord(**row)
        score = SequenceMatcher(None, needle, vendor.vendor_name.strip().lower()).ratio()
        if score > best_score:
            best, best_score = vendor, score
    if best is not None and best_score >= threshold:
        logger.debug("fuzzy vendor match: %s ~ %s (%.2f)", name, best.vendor_name, best_score)
        return best
    return None
