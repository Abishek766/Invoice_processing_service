"""Logging setup and request-scoped structured log helpers (utility, not middleware)."""

from __future__ import annotations

import logging
import os
from typing import Any

_CONFIGURED = False


def setup_logging() -> None:
    """Idempotent root logging configuration honouring LOG_LEVEL."""
    global _CONFIGURED
    if _CONFIGURED:
        return
    level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s :: %(message)s",
    )
    _CONFIGURED = True


def log_event(logger: logging.Logger, event: str, **fields: Any) -> None:
    """Structured one-line event log with request-scoped fields."""
    payload = " ".join(f"{key}={value}" for key, value in fields.items())
    logger.info("%s %s", event, payload)
