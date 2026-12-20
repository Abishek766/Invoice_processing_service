"""Deterministic-ish ID generation: REQ-YYYY-NNNN plus UUID-suffixed record IDs."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone


def new_request_id(existing_count: int = 0) -> str:
    year = datetime.now(tz=timezone.utc).year
    return f"REQ-{year}-{existing_count + 1:04d}"


def new_prefixed_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4()}"


def new_invoice_id() -> str:
    return new_prefixed_id("INV")


def new_review_id() -> str:
    return new_prefixed_id("REV")


def new_error_id() -> str:
    return new_prefixed_id("ERR")


def new_log_id() -> str:
    return new_prefixed_id("LOG")
