"""Deduction Service invocation: POST /Deduction over SSE and parse the final event.

Transport only: request payload assembly from typed inputs, streaming read,
final-event parsing. Decision → status mapping stays in services/decision_service.

Retry Strategy:
- HTTP 400: Parse error message → extract missing fields → rebuild payload → retry
- HTTP 500: Retry same payload (server issue)
- stream_failed: Retry same payload (infrastructure issue)
- Max retries: 3 attempts total
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Awaitable, Callable

import httpx

from src.config import settings
from src.schemas.client import (
    AvailableContext,
    DeductionFinalEvent,
    DeductionRequestPayload,
    ExtractedDocument,
)
from src.utils.exceptions import DeductionServiceError

logger = logging.getLogger(__name__)

Transport = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]

MAX_DEDUCTION_RETRIES = 3


class DeductionClient:
    """Async client for the Invoice Deduction Service's SSE endpoint."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float | None = None,
        transport: Transport | None = None,
    ) -> None:
        self.base_url = (base_url or settings.DEDUCTION_SERVICE_URL).rstrip("/")
        self.timeout = (
            timeout if timeout is not None else settings.DEDUCTION_SERVICE_TIMEOUT_SECONDS
        )
        self._transport = transport

    async def call(
        self,
        *,
        request_id: str,
        missing_fields: list[str],
        extracted_document: ExtractedDocument | dict[str, Any],
        available_context: AvailableContext | dict[str, Any] | None = None,
        event_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> DeductionFinalEvent:
        """Invoke POST /Deduction with retry logic for 400/500/stream_failed errors."""
        
        # Prepare initial payload
        if isinstance(extracted_document, ExtractedDocument):
            document_payload = extracted_document.model_dump(mode="json")
        else:
            document_payload = extracted_document
        
        context_payload: dict[str, Any] | None = None
        if available_context is not None:
            context_payload = (
                available_context.model_dump(mode="json")
                if isinstance(available_context, AvailableContext)
                else dict(available_context)
            )
        
        current_missing_fields = missing_fields.copy()
        
        # Retry loop: max 3 attempts
        for attempt in range(1, MAX_DEDUCTION_RETRIES + 1):
            try:
                payload = DeductionRequestPayload(
                    request_id=request_id,
                    missing_fields=current_missing_fields,
                    extracted_document=document_payload,
                    available_context=context_payload,
                ).model_dump(mode="json")
                
                logger.info(
                    "[%s] Deduction Service attempt %d/%d | missing_fields=%s",
                    request_id, attempt, MAX_DEDUCTION_RETRIES, current_missing_fields
                )
                
                # Log the actual request payload sent to deduction service
                logger.debug(
                    "[%s] Deduction Service request payload: %s",
                    request_id, json.dumps(payload, indent=2, default=str)
                )
                
                final_payload = (
                    await self._transport(payload)
                    if self._transport is not None
                    else await self._stream_request(payload, event_callback=event_callback)
                )
                
                try:
                    final = DeductionFinalEvent.model_validate(final_payload)
                except Exception as exc:
                    raise DeductionServiceError(f"invalid final event from Deduction Service: {exc}") from exc
                
                # Check for stream failures
                if final.stream_status == "stream_failed":
                    error_msg = final.error or "unknown error"
                    logger.warning(
                        "[%s] Deduction Service stream failed on attempt %d: %s",
                        request_id, attempt, error_msg
                    )
                    
                    if attempt < MAX_DEDUCTION_RETRIES:
                        logger.info("[%s] Retrying deduction service (attempt %d/%d)", 
                                   request_id, attempt + 1, MAX_DEDUCTION_RETRIES)
                        continue  # Retry
                    else:
                        raise DeductionServiceError(
                            f"Deduction Service stream failed after {MAX_DEDUCTION_RETRIES} attempts: {error_msg}"
                        )
                
                # Success - return the result
                logger.info(
                    "Deduction Service decision=%s (request=%s, attempt=%d/%d)",
                    final.decision, request_id, attempt, MAX_DEDUCTION_RETRIES
                )
                return final
                
            except DeductionServiceError as exc:
                # Check if it's a 400 Bad Request error
                error_str = str(exc)
                if "HTTP 400" in error_str:
                    logger.warning(
                        "[%s] Deduction Service returned HTTP 400 on attempt %d: %s",
                        request_id, attempt, error_str
                    )
                    
                    # Try to extract and fix missing fields
                    fixed_fields = self._extract_and_fix_missing_fields(error_str, current_missing_fields)
                    if fixed_fields != current_missing_fields:
                        logger.info(
                            "[%s] Extracted additional fields from error: %s",
                            request_id, fixed_fields
                        )
                        current_missing_fields = fixed_fields
                        
                        if attempt < MAX_DEDUCTION_RETRIES:
                            logger.info("[%s] Retrying deduction service with fixed fields (attempt %d/%d)",
                                       request_id, attempt + 1, MAX_DEDUCTION_RETRIES)
                            continue  # Retry with updated missing_fields
                
                # For HTTP 500 or other errors, retry if we have attempts left
                if "HTTP 500" in error_str or "TimeoutException" in error_str or "HTTPError" in error_str:
                    logger.warning(
                        "[%s] Deduction Service returned server error on attempt %d: %s",
                        request_id, attempt, error_str
                    )
                    
                    if attempt < MAX_DEDUCTION_RETRIES:
                        logger.info("[%s] Retrying deduction service (attempt %d/%d)",
                                   request_id, attempt + 1, MAX_DEDUCTION_RETRIES)
                        continue  # Retry
                    else:
                        raise DeductionServiceError(
                            f"Deduction Service unavailable after {MAX_DEDUCTION_RETRIES} attempts"
                        )
                
                # Unrecoverable error - raise immediately
                raise
        
        # Should not reach here, but fail safely
        raise DeductionServiceError(
            f"Deduction Service failed after {MAX_DEDUCTION_RETRIES} attempts"
        )
    
    def _extract_and_fix_missing_fields(
        self, error_message: str, current_missing_fields: list[str]
    ) -> list[str]:
        """
        Extract additional missing fields from HTTP 400 error message.
        
        Error format example:
        "1 validation error for DeductionRequest
         extracted_document
           Field required (type=missing)"
        
        Returns the updated missing_fields list with any fields found in the error.
        """
        fixed_fields = current_missing_fields.copy()
        
        # Pattern to find field names mentioned in validation errors
        # Looks for patterns like "field_name" or just field names
        field_patterns = [
            r"(\w+)\s*\n\s*Field required",  # Field required (type=missing)
            r"validation error for DeductionRequest\s*\n\s*(\w+)",  # First error field
        ]
        
        for pattern in field_patterns:
            matches = re.findall(pattern, error_message, re.MULTILINE)
            for field_name in matches:
                if field_name not in fixed_fields and field_name != "DeductionRequest":
                    logger.info("Extracted field from error: %s", field_name)
                    fixed_fields.append(field_name)
        
        return fixed_fields

    async def _stream_request(self, payload: dict[str, Any], event_callback: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}/Deduction"
        last_data: dict[str, Any] | None = None
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream("POST", url, json=payload) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", "replace")
                        raise DeductionServiceError(
                            f"Deduction Service returned HTTP {response.status_code}: {body[:300]}"
                        )
                    async for line in response.aiter_lines():
                        if line.startswith("data:"):
                            raw = line[len("data:"):].strip()
                            if not raw:
                                continue
                            try:
                                last_data = json.loads(raw)
                                
                                # Relay ALL events to callback if provided
                                if event_callback:
                                    # For tool_started/tool_completed events, format them nicely
                                    if last_data.get("event") in ("tool_started", "tool_completed"):
                                        # Create a readable message for the tool event
                                        tool_name = last_data.get("tool", "unknown")
                                        event_type = last_data.get("event", "")
                                        message = f"Tool: {tool_name.replace('_', ' ').title()} - {event_type.replace('_', ' ').title()}"
                                        
                                        formatted_event = {
                                            "event": last_data.get("event"),
                                            "tool": tool_name,
                                            "message": message,
                                        }
                                        event_callback(formatted_event)
                                    else:
                                        # For other events (stream_completed, etc.), relay as-is
                                        event_callback(last_data)
                            except json.JSONDecodeError:
                                logger.warning("unparseable SSE data line: %s", raw[:200])
        except httpx.TimeoutException as exc:
            raise DeductionServiceError(
                f"Deduction Service timed out after {self.timeout}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise DeductionServiceError(
                f"{type(exc).__name__} calling Deduction Service: {exc}"
            ) from exc

        if last_data is None:
            raise DeductionServiceError("Deduction Service stream closed without a final event")
        return last_data
