"""Validation results and workflow state models shared by services and workflows."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Outcome = Literal["accept", "human_review", "reject"]


class ValidationResult(BaseModel):
    stage: str
    passed: bool
    outcome: Outcome
    details: str
    data: dict[str, Any] | None = None


class PrescreenResult(BaseModel):
    outcome: Outcome
    details: str
    vendor: dict[str, Any] | None = None        # full VendorRecord dump when verified
    po_context: dict[str, Any] | None = None     # verified PO context (record + items)


class RequiredFieldsAssessment(BaseModel):
    scenario: Literal["all_missing", "all_present", "some_missing"]
    missing_fields: list[str] = Field(default_factory=list)
    present_fields: list[str] = Field(default_factory=list)
    coverage: float = 0.0                        # present_required / total_required
