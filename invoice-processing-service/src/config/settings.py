"""Configuration loading: thresholds file plus environment-derived service settings."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError, model_validator

logger = logging.getLogger(__name__)


class ConfigurationError(RuntimeError):
    """Raised when configuration is absent, malformed, or invalid."""


class ThresholdConfig(BaseModel):
    """All configurable thresholds consumed by the processing pipeline."""

    confidence_acceptance_threshold: float = Field(..., gt=0, le=1)
    confidence_rejection_threshold: float = Field(..., gt=0, le=1)
    vendor_name_similarity_threshold: float = Field(..., gt=0, le=1)
    variance_acceptance_threshold: float = Field(..., ge=0)
    variance_rejection_threshold: float = Field(..., ge=0)
    tax_acceptance_threshold: float = Field(..., ge=0)
    tax_rejection_threshold: float = Field(..., ge=0)
    po_eligible_statuses: list[str] = Field(
        default_factory=lambda: ["processing", "partially_completed"]
    )
    llm_item_matching_enabled: bool = True

    @model_validator(mode="after")
    def acceptance_must_exceed_rejection(self) -> "ThresholdConfig":
        if self.confidence_acceptance_threshold <= self.confidence_rejection_threshold:
            raise ValueError("confidence acceptance threshold must exceed rejection threshold")
        if self.variance_rejection_threshold <= self.variance_acceptance_threshold:
            raise ValueError("variance rejection threshold must exceed acceptance threshold")
        if self.tax_rejection_threshold <= self.tax_acceptance_threshold:
            raise ValueError("tax rejection threshold must exceed acceptance threshold")
        return self


CONFIG_FILE = Path(os.getenv("CONFIG_PATH", "config/thresholds.json"))
DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads"))

MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "10"))
ALLOWED_CONTENT_TYPES = (
    "application/pdf",
)

# External services
LLAMAPARSE_API_BASE = os.getenv("LLAMAPARSE_API_BASE", "https://api.cloud.llamaindex.ai")
LLAMAPARSE_API_KEY = os.getenv("LLAMAPARSE_API_KEY", "")
LLAMAPARSE_TIMEOUT_SECONDS = float(os.getenv("LLAMAPARSE_TIMEOUT_SECONDS", "120"))
LLAMAPARSE_POLL_INTERVAL_SECONDS = float(os.getenv("LLAMAPARSE_POLL_INTERVAL_SECONDS", "2"))

GROQ_API_URL = os.getenv("GROQ_API_URL", "https://api.groq.com/openai/v1/chat/completions")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
GROQ_TIMEOUT_SECONDS = float(os.getenv("GROQ_TIMEOUT_SECONDS", "30"))

DEDUCTION_SERVICE_URL = os.getenv("DEDUCTION_SERVICE_URL", "http://localhost:8001")
DEDUCTION_SERVICE_TIMEOUT_SECONDS = float(os.getenv("DEDUCTION_SERVICE_TIMEOUT", "120"))

# Data files shared (single source of truth) with the Deduction Service.
SHARED_DATA_FILES = (
    "vendors.json",
    "purchase_orders.json",
    "purchase_order_items.json",
)

# Data files owned by this service; auto-initialised as empty arrays.
OWNED_DATA_FILES = (
    "requests.json",
    "invoices.json",
    "reviews.json",
    "error_logs.json",
    "llm_logs.json",
)

_settings_singleton: ThresholdConfig | None = None


def load_settings(config_path: str | Path | None = None) -> ThresholdConfig:
    """Read, parse, and validate the threshold JSON file."""
    path = Path(config_path) if config_path else CONFIG_FILE
    if not path.is_file():
        raise ConfigurationError(f"threshold configuration file not found: {path}")
    try:
        raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"malformed threshold configuration JSON: {exc}") from exc
    try:
        cfg = ThresholdConfig(**raw)
    except ValidationError as exc:
        raise ConfigurationError(f"invalid threshold configuration: {exc}") from exc
    logger.info("configuration loaded from %s", path)
    return cfg


def ensure_business_data_files(data_dir: Path | None = None) -> None:
    """Fail startup when shared data files are absent; initialise owned files."""
    base = Path(data_dir) if data_dir else DATA_DIR
    missing = [name for name in SHARED_DATA_FILES if not (base / name).is_file()]
    if missing:
        raise ConfigurationError(
            f"required shared data file(s) missing in {base}: {', '.join(missing)}"
        )
    base.mkdir(parents=True, exist_ok=True)
    for name in OWNED_DATA_FILES:
        target = base / name
        if not target.is_file():
            target.write_text("[]", encoding="utf-8")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    logger.info("data layer ready in %s", base)


def set_settings(settings: ThresholdConfig) -> None:
    global _settings_singleton
    _settings_singleton = settings


def get_settings() -> ThresholdConfig:
    if _settings_singleton is None:
        raise ConfigurationError("settings not loaded; application startup did not run")
    return _settings_singleton
