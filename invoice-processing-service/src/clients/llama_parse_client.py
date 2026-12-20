"""LlamaParse v2 invocation — uploads the document and polls for parsed markdown.

API reference: https://developers.llamaindex.ai/llamaparse/parse/guides/api-reference/

Upload + parse in one request:
    POST  /api/v2/parse/upload   (multipart/form-data: file + configuration JSON string)

Poll status and retrieve result:
    GET   /api/v2/parse/{job_id}?expand=markdown

Transport only: job submission, polling, timeout handling. Field structuring
from the parsed markdown is done by the extraction service via the Groq client.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass

import httpx

from src.config import settings
from src.utils.exceptions import LlamaParseError

logger = logging.getLogger(__name__)


@dataclass
class ParseResult:
    job_id: str
    markdown: str
    processing_time_ms: float
    input_tokens: int | None = None   # LlamaParse does not report token usage
    output_tokens: int | None = None


class LlamaParseClient:
    """Async LlamaParse v2 job client (upload → poll → markdown)."""

    # v2 paths (relative to base_url)
    _UPLOAD_PATH = "/api/v2/parse/upload"
    _RESULT_PATH = "/api/v2/parse/{job_id}"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        poll_interval: float | None = None,
    ) -> None:
        self.api_key = api_key or settings.LLAMAPARSE_API_KEY
        self.base_url = (base_url or settings.LLAMAPARSE_API_BASE).rstrip("/")
        self.timeout = timeout if timeout is not None else settings.LLAMAPARSE_TIMEOUT_SECONDS
        self.poll_interval = (
            poll_interval if poll_interval is not None
            else settings.LLAMAPARSE_POLL_INTERVAL_SECONDS
        )

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise LlamaParseError("LLAMAPARSE_API_KEY is not configured")
        return {"Authorization": f"Bearer {self.api_key}"}

    async def parse(
        self,
        *,
        file_bytes: bytes,
        filename: str,
        content_type: str = "application/pdf",
    ) -> ParseResult:
        started = time.perf_counter()

        async with httpx.AsyncClient(timeout=self.timeout) as client:

            # ── Step 1: Upload + start parse job ──────────────────────────────
            # POST /api/v2/parse/upload
            # multipart fields:
            #   file          → the PDF bytes
            #   configuration → JSON string with tier / version options
            configuration = json.dumps({"tier": "fast", "version": "latest"})
            try:
                submit = await client.post(
                    f"{self.base_url}{self._UPLOAD_PATH}",
                    headers=self._headers(),
                    files={"file": (filename, file_bytes, content_type)},
                    data={"configuration": configuration},
                )
            except httpx.HTTPError as exc:
                raise LlamaParseError(
                    f"LlamaParse upload failed: {type(exc).__name__}: {exc}"
                ) from exc

            if submit.status_code >= 400:
                raise LlamaParseError(
                    f"LlamaParse upload returned HTTP {submit.status_code}: "
                    f"{submit.text[:300]}"
                )

            try:
                submit_body = submit.json()
            except ValueError as exc:
                raise LlamaParseError(
                    "LlamaParse upload returned a non-JSON body"
                ) from exc

            # v2 returns the job id as top-level "id"
            job_id = submit_body.get("id")
            if not job_id:
                raise LlamaParseError(
                    f"LlamaParse upload response missing job id. Body: {submit_body}"
                )

            logger.info("LlamaParse job %s submitted (file=%s)", job_id, filename)

            # ── Step 2: Poll until COMPLETED ──────────────────────────────────
            # GET /api/v2/parse/{job_id}?expand=markdown
            # v2 wraps everything in a top-level "job" object.
            # Status values: PENDING | RUNNING | COMPLETED | FAILED | CANCELLED
            deadline = started + self.timeout
            result_body: dict = {}

            while True:
                try:
                    result = await client.get(
                        f"{self.base_url}{self._RESULT_PATH.format(job_id=job_id)}",
                        headers=self._headers(),
                        params={"expand": "markdown"},
                    )
                except httpx.HTTPError as exc:
                    raise LlamaParseError(
                        f"LlamaParse result fetch failed: {type(exc).__name__}: {exc}"
                    ) from exc

                if result.status_code >= 400:
                    raise LlamaParseError(
                        f"LlamaParse result returned HTTP {result.status_code}: "
                        f"{result.text[:300]}"
                    )

                try:
                    result_body = result.json()
                except ValueError as exc:
                    raise LlamaParseError(
                        "LlamaParse result returned a non-JSON body"
                    ) from exc

                # v2 wraps response in a "job" object
                job = result_body.get("job", result_body)
                status = (job.get("status") or "").upper()

                if status == "COMPLETED":
                    break
                if status in ("FAILED", "CANCELLED"):
                    error_msg = job.get("error_message") or status
                    raise LlamaParseError(
                        f"LlamaParse job {job_id} ended with status {status}: {error_msg}"
                    )
                # PENDING or RUNNING — keep polling
                if time.perf_counter() > deadline:
                    raise LlamaParseError(
                        f"LlamaParse job {job_id} did not finish within {self.timeout}s "
                        f"(last status: {status})"
                    )
                await asyncio.sleep(self.poll_interval)

        markdown = _extract_markdown(result_body)
        elapsed_ms = (time.perf_counter() - started) * 1000
        logger.info(
            "LlamaParse job %s finished (%.0fms, %d chars)",
            job_id, elapsed_ms, len(markdown),
        )
        return ParseResult(
            job_id=str(job_id),
            markdown=markdown,
            processing_time_ms=elapsed_ms,
        )


def _extract_markdown(body: dict) -> str:
    """Pull the markdown text out of a v2 GET /api/v2/parse/{job_id} response.

    v2 structure (with expand=markdown):
    {
        "job": {
            "id": "...",
            "status": "COMPLETED",
            "markdown": [
                {"page": 1, "md": "# Invoice\\n..."},
                {"page": 2, "md": "..."}
            ]
        }
    }
    Falls back to common legacy shapes so the client degrades gracefully.
    """
    # v2 primary shape
    job = body.get("job", body)

    # markdown is a list of page objects with "md" key
    pages = job.get("markdown")
    if isinstance(pages, list):
        chunks = [
            p.get("md") or p.get("text") or ""
            for p in pages
            if isinstance(p, dict)
        ]
        combined = "\n\n".join(c for c in chunks if c)
        if combined.strip():
            return combined

    # markdown_full is the concatenated string (if expand=markdown_full was used)
    markdown_full = job.get("markdown_full")
    if isinstance(markdown_full, str) and markdown_full.strip():
        return markdown_full

    # Fallback: plain text fields
    for key in ("text_full", "text", "content", "markdown"):
        value = job.get(key)
        if isinstance(value, str) and value.strip():
            return value

    # Last resort: dump the whole body
    return json.dumps(body, default=str)
