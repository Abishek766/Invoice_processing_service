"""Append-only error logs (data/error_logs.json)."""

from __future__ import annotations

import logging

from src.repository import file_lock, read_json_array, write_json_array
from src.schemas.log_entry import ErrorLogEntry

logger = logging.getLogger(__name__)

FILENAME = "error_logs.json"


def append_error_log(entry: ErrorLogEntry) -> None:
    logger.debug("error_log: stage=%s type=%s", entry.processing_stage, entry.error_type)
    with file_lock(FILENAME):
        rows = read_json_array(FILENAME)
        rows.append(entry.model_dump(mode="json"))
        write_json_array(FILENAME, rows)
