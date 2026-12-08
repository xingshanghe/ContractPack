"""Backward-compatible OCR stub helpers (delegates to ocr.stub)."""

from __future__ import annotations

from contractpack.s2_parse.ocr.stub import StubOcrProvider, pdf_page_count

_stub = StubOcrProvider()


def stub_ocr_pages(
    blob: bytes,
    page_nos: list[int],
    *,
    widths: dict[int, float] | None = None,
    heights: dict[int, float] | None = None,
) -> tuple:
    return _stub._stub_pages(blob, page_nos, widths=widths, heights=heights)


def stub_image_as_single_page(blob: bytes) -> tuple:
    return _stub.ocr_image(blob)


__all__ = ["stub_ocr_pages", "stub_image_as_single_page", "pdf_page_count"]
