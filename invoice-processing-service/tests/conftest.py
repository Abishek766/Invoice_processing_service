"""Shared pytest fixtures: test client, mock external services, temp data dir."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="session", autouse=True)
def _test_data_dir(tmp_path_factory):
    """Point the service at a temporary data directory seeded with minimal fixtures."""
    base = tmp_path_factory.mktemp("data")
    vendors: list[dict[str, Any]] = [
        {
            "vendor_id": "V001",
            "vendor_name": "ABC Technologies Pvt Ltd",
            "gst_number": "27AABCT1234A1Z5",
            "contact_details": {"email": "accounts@abctech.com", "phone": "+91-9876543210"},
            "approval_status": "approved",
            "authorized_representatives": ["Rajesh Kumar"],
        }
    ]
    pos: list[dict[str, Any]] = [
        {
            "po_id": "PO001",
            "vendor_id": "V001",
            "po_number": "PO-2026-0001",
            "po_date": "2026-01-15",
            "status": "processing",
            "total_amount": 150000.00,
            "remaining_balance": 150000.00,
            "tax_rate": 0.18,
        }
    ]
    po_items: list[dict[str, Any]] = [
        {
            "po_item_id": "POI001",
            "po_id": "PO001",
            "item_description": "Laptop, 16GB RAM, 512GB SSD",
            "quantity": 2,
            "unit_price": 65000.00,
            "amount": 130000.00,
            "invoiced_quantity": 0.0,
        }
    ]
    for filename, payload in [
        ("vendors.json", vendors),
        ("purchase_orders.json", pos),
        ("purchase_order_items.json", po_items),
        ("requests.json", []),
        ("invoices.json", []),
        ("reviews.json", []),
        ("error_logs.json", []),
        ("llm_logs.json", []),
    ]:
        (base / filename).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    os.environ["DATA_DIR"] = str(base)
    os.environ["CONFIG_PATH"] = str(Path(__file__).resolve().parent.parent / "config" / "thresholds.json")
    os.environ["UPLOAD_DIR"] = str(tmp_path_factory.mktemp("uploads"))
    yield base


@pytest.fixture()
def test_client():
    from src.main import create_app
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture()
def mock_llama_parse(mocker):
    """Return a fixed parsed markdown string from LlamaParse."""
    from src.clients.llama_parse_client import ParseResult

    result = ParseResult(
        job_id="test-job-001",
        markdown="Invoice Number: INV-TEST-001\nVendor: ABC Technologies Pvt Ltd",
        processing_time_ms=500.0,
    )
    return mocker.patch(
        "src.clients.llama_parse_client.LlamaParseClient.parse",
        return_value=result,
    )


@pytest.fixture()
def mock_groq(mocker):
    """Return a fixed structured extraction JSON from Groq."""
    from src.schemas.llm import LLMResponse

    content = json.dumps(
        {
            "invoice_number": "INV-TEST-001",
            "invoice_date": "2026-12-14",
            "due_date": "2026-12-28",
            "vendor_name": "ABC Technologies Pvt Ltd",
            "gst_number": "27AABCT1234A1Z5",
            "vendor_email": "accounts@abctech.com",
            "vendor_contact": None,
            "po_number": "PO-2026-0001",
            "signature": None,
            "authorized_signatory": None,
            "subtotal": 130000.0,
            "tax_amount": 23400.0,
            "tax_rate": 18.0,
            "total_amount": 153400.0,
            "items": [
                {
                    "description": "Laptop, 16GB RAM, 512GB SSD",
                    "quantity": 2.0,
                    "unit_price": 65000.0,
                    "amount": 130000.0,
                }
            ],
        }
    )
    return mocker.patch(
        "src.clients.groq_client.GroqClient.complete",
        return_value=LLMResponse(
            content=content, input_tokens=800, output_tokens=350, processing_time_ms=600.0
        ),
    )


@pytest.fixture()
def mock_deduction_client(mocker):
    """Return a 'completed' decision from the Deduction Service."""
    from src.schemas.client import DeductionFinalEvent, DeductionResultPayload

    final = DeductionFinalEvent(
        stream_status="stream_completed",
        decision="completed",
        result=DeductionResultPayload(
            request_id="test-req-001",
            decision="completed",
            detected_fields={},
            unresolved_fields=[],
        ),
    )
    return mocker.patch(
        "src.clients.deduction_client.DeductionClient.call",
        return_value=final,
    )
