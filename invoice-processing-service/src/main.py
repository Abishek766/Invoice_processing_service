"""FastAPI application factory and lifespan — mirrors the Deduction Service main.py."""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()  # load .env from the service root before any module reads env vars

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from src.api.middleware.error_handler import processing_exception_handler
from src.api.routes.health import router as health_router
from src.api.routes.processing import router as processing_router
from src.api.routes.status import router as status_router
from src.config.settings import (
    ConfigurationError,
    ensure_business_data_files,
    load_settings,
    set_settings,
)
from src.schemas.response import ErrorResponse
from src.utils.exceptions import ProcessingException
from src.utils.logging import setup_logging

setup_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    ensure_business_data_files()
    set_settings(settings)
    logger.info("invoice-processing-service started")
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Invoice Processing Service",
        description=(
            "Service 1: Invoice extraction, validation, and approval workflow "
            "with SSE progress streaming."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )

    # Add CORS middleware for all origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health_router)
    app.include_router(processing_router)
    app.include_router(status_router)

    @app.exception_handler(ProcessingException)
    async def _processing_exc(request: Request, exc: ProcessingException) -> JSONResponse:
        return await processing_exception_handler(request, exc)

    @app.exception_handler(RequestValidationError)
    async def _validation_exc(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=ErrorResponse(
                error="ValidationError",
                message=str(exc.errors()[:5]),
            ).model_dump(mode="json"),
        )

    @app.exception_handler(ConfigurationError)
    async def _config_exc(request: Request, exc: ConfigurationError) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content=ErrorResponse(
                error="ConfigurationError", message=str(exc)
            ).model_dump(mode="json"),
        )

    return app


app = create_app()
