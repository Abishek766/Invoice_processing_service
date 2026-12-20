"""Append-only LLM invocation logs (data/llm_logs.json)."""

from __future__ import annotations

import logging

from src.repository import file_lock, read_json_array, write_json_array
from src.schemas.log_entry import LLMLogEntry

logger = logging.getLogger(__name__)

FILENAME = "llm_logs.json"


def append_llm_log(entry: LLMLogEntry) -> None:
    logger.debug(
        "llm_log: stage=%s service=%s model=%s in=%s out=%s tokens",
        entry.processing_stage, entry.service_name, entry.model_name,
        entry.input_tokens, entry.output_tokens,
    )
    with file_lock(FILENAME):
        rows = read_json_array(FILENAME)
        rows.append(entry.model_dump(mode="json"))
        write_json_array(FILENAME, rows)
