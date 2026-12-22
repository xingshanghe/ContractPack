"""Optional PDF file-space bbox enrich via pypdfium2 (enrich-only)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from contractpack.anchors.quote import COORD_PDF_USER_SPACE
from contractpack.models.types import Block

# Soft import — geometry is optional.
try:
    import pypdfium2 as pdfium  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover
    pdfium = None  # type: ignore[assignment]


def pdfium_available() -> bool:
    return pdfium is not None


def should_enrich_pdf_geometry(mode: str) -> bool:
    """Resolve route.pdf_geometry mode to whether enrichment should run."""
    m = (mode or "auto").strip().lower()
    if m == "off":
        return False
    if m == "on":
        return True
    # auto
    return pdfium_available()


def _union_rect(rects: list[tuple[float, float, float, float]]) -> list[float] | None:
    if not rects:
        return None
    left = min(r[0] for r in rects)
    bottom = min(r[1] for r in rects)
    right = max(r[2] for r in rects)
    top = max(r[3] for r in rects)
    return [left, bottom, right, top]


def _search_rects_on_page(textpage: Any, needle: str) -> list[tuple[float, float, float, float]]:
    """Find axis-aligned rects covering ``needle`` on a PdfTextPage."""
    if not needle or not needle.strip():
        return []
    # Prefer full-page text index search via char boxes.
    try:
        page_text = textpage.get_text_bounded() or ""
    except Exception:  # noqa: BLE001
        return []
    # Normalize CRLF that pdfium often emits.
    hay = page_text.replace("\r\n", "\n").replace("\r", "\n")
    target = needle.replace("\r\n", "\n").replace("\r", "\n")
    # Try exact, then whitespace-collapsed.
    idx = hay.find(target)
    if idx < 0:
        hay_ws = " ".join(hay.split())
        target_ws = " ".join(target.split())
        idx_ws = hay_ws.find(target_ws)
        if idx_ws < 0:
            # Fallback: first 80 chars of needle.
            short = target[:80]
            idx = hay.find(short)
            if idx < 0:
                return []
            target = short
        else:
            # Cannot map ws index back reliably — use rect scan by bounded search chunks.
            return _rects_via_count(textpage, target_ws[:120] if target_ws else target)
    end = idx + len(target)
    rects: list[tuple[float, float, float, float]] = []
    try:
        n_chars = int(textpage.count_chars())
    except Exception:  # noqa: BLE001
        return _rects_via_count(textpage, target[:120])
    # Map string index → char index is best-effort (UCS-2 caveats); clamp.
    lo = max(0, min(idx, n_chars - 1)) if n_chars else 0
    hi = max(lo + 1, min(end, n_chars)) if n_chars else lo + 1
    for i in range(lo, hi):
        try:
            box = textpage.get_charbox(i)
        except Exception:  # noqa: BLE001
            continue
        if box is None:
            continue
        left, bottom, right, top = (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
        if right > left and top > bottom:
            rects.append((left, bottom, right, top))
    if rects:
        return rects
    return _rects_via_count(textpage, target[:120])


def _rects_via_count(textpage: Any, needle: str) -> list[tuple[float, float, float, float]]:
    """Fallback: scan pdfium text rectangles and keep those whose text contains needle."""
    if not needle.strip():
        return []
    out: list[tuple[float, float, float, float]] = []
    try:
        n = int(textpage.count_rects())
    except Exception:  # noqa: BLE001
        return []
    needle_cmp = " ".join(needle.split())
    for i in range(n):
        try:
            left, bottom, right, top = textpage.get_rect(i)
            frag = textpage.get_text_bounded(left, bottom, right, top) or ""
        except Exception:  # noqa: BLE001
            continue
        frag_cmp = " ".join(frag.replace("\r\n", "\n").split())
        if needle_cmp and needle_cmp in frag_cmp:
            out.append((float(left), float(bottom), float(right), float(top)))
        elif frag_cmp and frag_cmp in needle_cmp and len(frag_cmp) >= min(12, len(needle_cmp)):
            out.append((float(left), float(bottom), float(right), float(top)))
    return out


def enrich_blocks_with_pdf_bbox(
    blob: bytes,
    blocks: list[Block],
) -> tuple[list[Block], list[str]]:
    """Return new blocks with ``bbox`` filled when searchable; never changes text/char.

    Requires pypdfium2. On failure returns original blocks plus warnings.
    """
    warnings: list[str] = []
    if pdfium is None:
        warnings.append("pdf_geometry_skipped:pypdfium2_missing")
        return list(blocks), warnings
    if not blob or not blocks:
        return list(blocks), warnings

    try:
        doc = pdfium.PdfDocument(blob)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"pdf_geometry_open_failed:{type(exc).__name__}")
        return list(blocks), warnings

    page_cache: dict[int, Any] = {}
    enriched = 0
    out: list[Block] = []

    try:
        for block in blocks:
            if block.bbox is not None:
                out.append(block)
                continue
            text = (block.text or "").strip()
            if not text:
                out.append(block)
                continue
            page_no = int(block.page)
            if page_no < 1 or page_no > len(doc):
                out.append(block)
                continue
            if page_no not in page_cache:
                try:
                    page = doc[page_no - 1]
                    page_cache[page_no] = page.get_textpage()
                except Exception:  # noqa: BLE001
                    page_cache[page_no] = None
                    warnings.append(f"pdf_geometry_page_failed:{page_no}")
            textpage = page_cache[page_no]
            if textpage is None:
                out.append(block)
                continue
            rects = _search_rects_on_page(textpage, text)
            union = _union_rect(rects)
            if union is None:
                # Retry with first line only (heading-ish).
                first = text.splitlines()[0].strip() if text else ""
                if first and first != text:
                    union = _union_rect(_search_rects_on_page(textpage, first))
            if union is None:
                out.append(block)
                continue
            out.append(replace(block, bbox=union))
            enriched += 1
    finally:
        try:
            doc.close()
        except Exception:  # noqa: BLE001
            pass

    if enriched:
        warnings.append(f"pdf_geometry_enriched:{enriched}")
    else:
        warnings.append("pdf_geometry_enriched:0")
    return out, warnings


def stamp_span_coord_space(span: dict[str, Any]) -> dict[str, Any]:
    """Ensure bbox spans declare pdf_user_space."""
    if span.get("bbox") is not None and "coord_space" not in span:
        return {**span, "coord_space": COORD_PDF_USER_SPACE}
    return span
