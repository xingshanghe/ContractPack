"""OCR providers for scanned PDF / image pages."""

from contractpack.s2_parse.ocr.base import OcrProvider
from contractpack.s2_parse.ocr.registry import resolve_ocr_provider

__all__ = ["OcrProvider", "resolve_ocr_provider"]
