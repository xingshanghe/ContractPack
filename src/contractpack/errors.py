"""Reason codes and engine errors."""

from __future__ import annotations

from enum import Enum


class ReasonCode(str, Enum):
    """Stable reason codes for reject / partial / unresolved / dropped paths."""

    # S0 ingest / reject
    EMPTY_INPUT = "empty_input"
    TOO_LARGE = "too_large"
    ENCRYPTED = "encrypted"
    DECRYPT_FAILED = "decrypt_failed"
    UNSUPPORTED_FORMAT = "unsupported_format"
    CORRUPT_FILE = "corrupt_file"

    # Page / coverage
    PAGE_OK = "page_ok"
    PAGE_PARTIAL = "page_partial"
    PAGE_FAILED = "page_failed"
    EMPTY_TEXT = "empty_text"
    LOW_COVERAGE = "low_coverage"
    OCR_NOT_EXECUTED = "ocr_not_executed"

    # Route
    ROUTE_DOCX = "route_docx"
    ROUTE_PDF_TEXT = "route_pdf_text"
    ROUTE_PDF_MIXED = "route_pdf_mixed"
    ROUTE_PDF_OCR = "route_pdf_ocr"
    ROUTE_IMAGE = "route_image"
    ROUTE_PLAIN = "route_plain"
    ROUTE_HTML = "route_html"
    ROUTE_RTF = "route_rtf"
    ROUTE_DOC = "route_doc"
    ROUTE_OFD = "route_ofd"
    ROUTE_FALLBACK = "route_fallback"

    # Structure / extract (reserved for later stages)
    UNRESOLVED_REF = "unresolved_ref"
    UNRESOLVED_SET_REF = "unresolved_set_ref"
    DROPPED_REF = "dropped_ref"
    LOW_CONFIDENCE = "low_confidence"
    TABLE_DEGRADED = "table_degraded"
    BUDGET_VIOLATION = "budget_violation"

    # Config
    CONFIG_INVALID = "config_invalid"
    CONFIG_UNKNOWN_KEY = "config_unknown_key"
    CONFIG_MISSING_SECRET = "config_missing_secret"

    # Rules
    RULE_PACK_INVALID = "rule_pack_invalid"

    # Model / executor
    MODEL_OUTPUT_INVALID = "model_output_invalid"
    MODEL_TIMEOUT = "model_timeout"
    MODEL_UNAVAILABLE = "model_unavailable"
    EVIDENCE_MISMATCH = "evidence_mismatch"
    ABSTAINED = "abstained"
    MISSING_ITEMS = "missing_items"

    # Verify / package
    SCHEMA_INVALID = "schema_invalid"
    HASH_MISMATCH = "hash_mismatch"
    LEDGER_INCONSISTENT = "ledger_inconsistent"
    NOT_IMPLEMENTED = "not_implemented"


class ContractPackError(Exception):
    """Base error with a stable reason code."""

    def __init__(self, reason: ReasonCode, message: str) -> None:
        self.reason = reason
        super().__init__(message)


class RejectError(ContractPackError):
    """Input rejected before or during ingest."""


class VerifyError(ContractPackError):
    """Package failed verification."""
