"""Error middleware: maps ProcessingException → HTTP response (pre-streaming errors only).

During streaming, errors are communicated via SSE stream_failed events, not HTTP
status codes. This middleware only fires for exceptions raised *before* the
StreamingResponse is created (input validation, initialization failures).
"""

from __future__ import annotations

import logging

from fastapi import Request
from fastapi.responses import JSONResponse

from src.schemas.response import ErrorResponse
from src.utils.exceptions import ProcessingException

logger = logging.getLogger(__name__)


async def processing_exception_handler(
    request: Request, exc: ProcessingException
) -> JSONResponse:
    logger.warning(
        "pre-streaming error: %s — %s (request=%s)",
        exc.error_type,
        exc,
        request.headers.get("X-Request-ID", "—"),
    )
    return JSONResponse(
        status_code=exc.http_status_code,
        content=ErrorResponse(
            error=exc.error_type,
            message=str(exc),
        ).model_dump(mode="json"),
    )
