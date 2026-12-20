"""Health endpoints — mirrors the Deduction Service health pattern.

GET /health        liveness probe (is the process alive?)
GET /health/ready  readiness probe (config loaded + data files present?)
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.config.settings import DATA_DIR, SHARED_DATA_FILES, get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["Health"])


class LivenessResponse(BaseModel):
    status: str
    service: str


class ReadinessResponse(BaseModel):
    status: str
    service: str
    config_loaded: bool
    data_files: dict[str, bool]


@router.get(
    "",
    summary="Liveness probe",
    response_model=LivenessResponse,
)
def liveness() -> LivenessResponse:
    return LivenessResponse(status="ok", service="invoice-processing-service")


@router.get(
    "/ready",
    summary="Readiness probe",
    response_model=ReadinessResponse,
    responses={503: {"description": "Service not ready"}},
)
def readiness() -> ReadinessResponse:
    config_loaded = False
    try:
        get_settings()
        config_loaded = True
    except Exception:
        pass

    data_files = {
        name: (Path(DATA_DIR) / name).is_file() for name in SHARED_DATA_FILES
    }
    all_ready = config_loaded and all(data_files.values())

    response = ReadinessResponse(
        status="ready" if all_ready else "not_ready",
        service="invoice-processing-service",
        config_loaded=config_loaded,
        data_files=data_files,
    )
    if not all_ready:
        raise HTTPException(status_code=503, detail=response.model_dump())
    return response
