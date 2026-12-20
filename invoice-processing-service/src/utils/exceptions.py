"""Custom exceptions mapped to HTTP responses by the error middleware."""

from __future__ import annotations


class ProcessingException(Exception):
    """Base exception for processing errors (pre-streaming HTTP mapping)."""

    http_status_code: int = 500
    error_type: str = "ProcessingError"


class DuplicateInvoiceError(ProcessingException):
    http_status_code = 400
    error_type = "DuplicateInvoice"


class InvalidFileError(ProcessingException):
    http_status_code = 400
    error_type = "InvalidFile"


class RequestNotFoundError(ProcessingException):
    http_status_code = 400
    error_type = "RequestNotFound"


class MissingRejectionDetailsError(ProcessingException):
    http_status_code = 400
    error_type = "MissingRejectionDetails"


class InvalidReviewStatusError(ProcessingException):
    http_status_code = 400
    error_type = "InvalidReviewStatus"


class InvalidSourceTypeError(ProcessingException):
    http_status_code = 400
    error_type = "InvalidSourceType"


class DeductionServiceError(ProcessingException):
    http_status_code = 500
    error_type = "DeductionServiceError"


class LlamaParseError(ProcessingException):
    http_status_code = 500
    error_type = "ExtractionError"


class ExternalServiceError(ProcessingException):
    http_status_code = 502
    error_type = "ExternalServiceError"


class PORecordNotFoundError(ProcessingException):
    http_status_code = 500
    error_type = "PONotFound"
