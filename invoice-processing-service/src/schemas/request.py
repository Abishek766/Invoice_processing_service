"""Request schemas: review form model (extraction/retry arrive as multipart form fields)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator


class ReviewFormModel(BaseModel):
    """Typed mirror of the review form fields; validates rejection details."""

    source_type: Literal["review"]
    request_id: str = Field(..., min_length=1)
    processing_stage: Optional[str] = None
    review: Literal["approved", "rejected"]
    reason: Optional[str] = None
    reason_id: Optional[str] = None

    @model_validator(mode="after")
    def rejection_details_required(self) -> "ReviewFormModel":
        if self.review == "rejected":
            for value, label in ((self.reason, "reason"), (self.reason_id, "reason_id")):
                if not value or not str(value).strip():
                    raise ValueError(f"{label} is required when review == 'rejected'")
        return self
