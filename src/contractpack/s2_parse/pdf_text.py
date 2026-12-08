"""Text-layer PDF parser → pages + blocks."""

from __future__ import annotations

import io
import re

from pypdf import PdfReader

from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page

_HEADING_RE = re.compile(
    r"^(第[一二三四五六七八九十百千0-9]+[章节条款]|[0-9]+(\.[0-9]+)*|[（(][一二三四五六七八九十]+[)）])\s*\S+"
)


def _page_media_size(page: object) -> tuple[float, float]:
    try:
        box = page.mediabox  # type: ignore[attr-defined]
        return float(box.width), float(box.height)
    except Exception:  # noqa: BLE001
        return 595.0, 842.0


def parse_pdf_text(
    blob: bytes,
    *,
    ocr_pages: set[int] | None = None,
    partial_threshold: float = 0.9,
    chars_per_page: int = 1800,
) -> tuple[list[Page], list[Block]]:
    """Extract text blocks per page. OCR pages (if marked) become failed/partial stubs in W1."""
    ocr_pages = ocr_pages or set()
    reader = PdfReader(io.BytesIO(blob))
    pages: list[Page] = []
    blocks: list[Block] = []
    order = 0
    global_char = 0

    for idx, pdf_page in enumerate(reader.pages, start=1):
        width, height = _page_media_size(pdf_page)
        pid = page_id(blob, idx, PARSER_VER, "none")

        if idx in ocr_pages:
            pages.append(
                Page(
                    no=idx,
                    width=width,
                    height=height,
                    status="failed",
                    adapter="ocr_planned",
                    coverage=0.0,
                    page_id=page_id(blob, idx, PARSER_VER, "ocr_stub"),
                    reason_code="ocr_not_executed",
                )
            )
            continue

        try:
            text = pdf_page.extract_text() or ""
        except Exception:  # noqa: BLE001
            text = ""

        # Split into non-empty lines as blocks (reading order approximation).
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        page_chars = sum(len(ln) for ln in lines)
        expected = float(chars_per_page)
        coverage = min(1.0, page_chars / expected) if expected else 0.0

        if not lines:
            status = "failed"
            reason = "empty_text"
            coverage = 0.0
        elif coverage < partial_threshold and page_chars < 200:
            # Sparse page → partial (supports half-blank injection tests).
            status = "partial"
            reason = "low_coverage"
        else:
            status = "ok"
            reason = "page_ok"
            coverage = max(coverage, 0.9) if page_chars >= 200 else coverage

        pages.append(
            Page(
                no=idx,
                width=width,
                height=height,
                status=status,  # type: ignore[arg-type]
                adapter="pdf_text",
                coverage=round(coverage, 4),
                page_id=pid,
                reason_code=reason,
            )
        )

        for ln in lines:
            btype = "heading" if _HEADING_RE.match(ln) else "paragraph"
            start = global_char
            end = start + len(ln)
            blocks.append(
                Block(
                    id=f"b_{order + 1}",
                    page=idx,
                    type=btype,
                    text=ln,
                    order=order,
                    bbox=None,
                    style={},
                    char_span=[start, end],
                )
            )
            global_char = end + 1
            order += 1

    return pages, blocks
