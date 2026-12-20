"""Invoice handling: file validation, checksums, upload storage, extraction pipeline.

Business logic only — LlamaParse/Groq invocation goes through the clients.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from src.clients.groq_client import GroqClient
from src.clients.llama_parse_client import LlamaParseClient
from src.config import settings
from src.prompts.loader import load_prompt
from src.schemas.client import ExtractedDocument
from src.utils.exceptions import InvalidFileError, LlamaParseError

logger = logging.getLogger(__name__)

_JSON_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class InvoiceService:
    """File handling, preprocessing, and extraction orchestration."""

    def __init__(
        self,
        llama_parse: LlamaParseClient | None = None,
        groq: GroqClient | None = None,
    ) -> None:
        self.llama_parse = llama_parse or LlamaParseClient()
        self.groq = groq or GroqClient()

    # --- Input validation ---

    def validate_file(self, *, content_type: str | None, size_bytes: int) -> None:
        if content_type and content_type not in settings.ALLOWED_CONTENT_TYPES:
            raise InvalidFileError(
                f"unsupported content type '{content_type}'; expected one of "
                f"{list(settings.ALLOWED_CONTENT_TYPES)}"
            )
        max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
        if size_bytes <= 0:
            raise InvalidFileError("uploaded file is empty")
        if size_bytes > max_bytes:
            raise InvalidFileError(
                f"uploaded file exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB limit"
            )

    def save_upload(
        self, *, request_id: str, filename: str, file_bytes: bytes
    ) -> Path:
        target_dir = Path(settings.UPLOAD_DIR) / request_id
        target_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename).name or "invoice.pdf"
        target = target_dir / safe_name
        target.write_bytes(file_bytes)
        logger.info("stored upload for %s at %s", request_id, target)
        return target

    # --- Extraction ---

    async def extract(
        self, *, request_id: str, file_bytes: bytes, filename: str, content_type: str
    ) -> tuple[ExtractedDocument, list[dict[str, Any]]]:
        """Run LlamaParse then Groq structuring; return the document and LLM log stubs.


        The returned log stubs carry per-call token usage and timings; callers
        persist them via `processing_service.log_llm`.
        """
        parse_result = await self.llama_parse.parse(
            file_bytes=file_bytes, filename=filename, content_type=content_type
        )
        logger.info(
            "[%s] LLAMAPARSE — job_id=%s completed in %.0fms",
            request_id, parse_result.job_id, parse_result.processing_time_ms,
        )
        llamaparse_log: dict[str, Any] = {
            "service_name": "llamaparse",
            "model_name": "llamaparse",
            "input_tokens": parse_result.input_tokens,
            "output_tokens": parse_result.output_tokens,
            "processing_time": parse_result.processing_time_ms,
        }

        system_prompt = load_prompt("extraction_guidance")
        completion = await self.groq.complete(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": parse_result.markdown},
            ]
        )
        groq_log: dict[str, Any] = {
            "service_name": "groq",
            "model_name": self.groq.model,
            "input_tokens": completion.input_tokens,
            "output_tokens": completion.output_tokens,
            "processing_time": completion.processing_time_ms,
        }

        # Debug: log what Groq returned
        logger.debug(
            "[%s] GROQ_RAW_RESPONSE — content_length=%d, content_preview=%s",
            request_id,
            len(completion.content or ""),
            (completion.content or "")[:200] if completion.content else "[EMPTY]"
        )

        document = self._parse_structured_document(completion.content or "")
        logger.info(
            "[%s] GROQ_STRUCTURING — model=%s input_tokens=%s output_tokens=%s",
            request_id, self.groq.model, completion.input_tokens, completion.output_tokens,
        )
        logger.info(
            "[%s] EXTRACTION — invoice_number=%s vendor=%s po_number=%s total=%s",
            request_id,
            document.invoice_number,
            document.vendor_name,
            document.po_number,
            document.total_amount,
        )
        return document, [llamaparse_log, groq_log]

    def _parse_structured_document(self, content: str) -> ExtractedDocument:
        cleaned = _JSON_FENCE.sub("", content.strip()).strip()
        logger.debug("_parse_structured_document: cleaned_content_length=%d, preview=%s", 
                    len(cleaned), cleaned[:200] if cleaned else "[EMPTY]")
        try:
            payload = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise LlamaParseError(
                f"extraction model returned unparseable JSON: {exc} | received: {repr(cleaned[:100])}"
            ) from exc
        try:
            return ExtractedDocument.model_validate(payload)
        except Exception as exc:  # noqa: BLE001 — narrow the failure to extraction domain
            raise LlamaParseError(f"extraction payload failed schema validation: {exc}") from exc
