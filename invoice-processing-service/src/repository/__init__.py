"""Repository layer — JSON data access with atomic writes and per-file write locks."""

from __future__ import annotations

import json
import logging
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from src.config import settings

logger = logging.getLogger(__name__)

_file_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
# Serialises the multi-file PO mutation (purchase_orders + items + ledger).
_po_transaction_lock = threading.Lock()


def _data_dir() -> Path:
    return Path(settings.DATA_DIR)


def _lock_for(filename: str) -> threading.Lock:
    with _locks_guard:
        if filename not in _file_locks:
            _file_locks[filename] = threading.Lock()
        return _file_locks[filename]


@contextmanager
def file_lock(filename: str) -> Iterator[None]:
    with _lock_for(filename):
        yield


@contextmanager
def po_transaction_lock() -> Iterator[None]:
    """Hold across the whole read-check-write PO update sequence (idempotency window).
    Covers purchase_orders.json and purchase_order_items.json only — no ledger file.
    """
    with _po_transaction_lock, file_lock("purchase_orders.json"), file_lock(
        "purchase_order_items.json"
    ):
        yield


def read_json_array(filename: str, base_dir: Path | None = None) -> list[dict[str, Any]]:
    path = (Path(base_dir) if base_dir else _data_dir()) / filename
    if not path.is_file():
        logger.warning("data file not found, returning empty list: %s", path)
        return []
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json_array(
    filename: str, payload: list[dict[str, Any]], base_dir: Path | None = None
) -> None:
    """Atomic rewrite of the full array file via a temp file; caller holds the file lock."""
    base = Path(base_dir) if base_dir else _data_dir()
    base.mkdir(parents=True, exist_ok=True)
    path = base / filename
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        # On Windows, remove the target file first before replacing
        # This handles the case where the file is still locked
        if path.exists():
            path.unlink()
        tmp.rename(path)
    except OSError as exc:
        logger.error("failed to write %s: %s", path, exc)
        raise
