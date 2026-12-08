"""Dispatch parse by RoutePlan."""

from __future__ import annotations

from typing import Any

from contractpack.errors import ReasonCode, RejectError
from contractpack.models.types import Block, Page, RoutePlan
from contractpack.s2_parse.doc_legacy import parse_legacy_doc
from contractpack.s2_parse.docx import parse_docx
from contractpack.s2_parse.html import parse_html
from contractpack.s2_parse.ocr.base import OcrProvider
from contractpack.s2_parse.ocr.registry import resolve_ocr_provider
from contractpack.s2_parse.ocr.stub import StubOcrProvider, pdf_page_count
from contractpack.s2_parse.ofd import parse_ofd
from contractpack.s2_parse.pdf_text import parse_pdf_text
from contractpack.s2_parse.plain import parse_plain
from contractpack.s2_parse.rtf import parse_rtf


def _ocr_page_set(route: RoutePlan, *, total_pages: int | None = None) -> set[int]:
    pages: set[int] = set()
    for span, kind in route.page_routes.items():
        if kind != "ocr":
            continue
        if "-" not in span:
            continue
        a, b = span.split("-", 1)
        start = int(a)
        if b == "end":
            if total_pages is None:
                continue
            end = int(total_pages)
        else:
            end = int(b)
        pages.update(range(start, end + 1))
    return pages


def parse_document(
    blob: bytes,
    route: RoutePlan,
    *,
    chars_per_page: int = 1800,
    ocr_provider: OcrProvider | None = None,
    ocr_lang: str = "chi_sim+eng",
    ocr_dpi: int = 200,
    ocr_engine: str = "auto",
) -> tuple[list[Page], list[Block], str, list[str]]:
    """
    Parse bytes per route plan.

    Returns (pages, blocks, ocr_ver, warnings).
    """
    chain = route.adapter_chain
    if not chain:
        raise RejectError(ReasonCode.UNSUPPORTED_FORMAT, "empty adapter_chain")

    provider = ocr_provider or resolve_ocr_provider(ocr_engine)
    ocr_ver = provider.version()
    head = chain[0]
    empty: list[str] = []

    if head == "docx_ooxml":
        pages, blocks = parse_docx(blob)
        return pages, blocks, "none", empty

    if head in {"libreoffice_docx", "doc_legacy"}:
        pages, blocks, warnings = parse_legacy_doc(blob)
        return pages, blocks, "none", warnings

    if head == "plain_text":
        md = any(v == "markdown" for v in route.page_routes.values())
        pages, blocks = parse_plain(blob, adapter="plain_text", markdown=md)
        return pages, blocks, "none", empty

    if head == "html_dom":
        pages, blocks = parse_html(blob)
        return pages, blocks, "none", empty

    if head == "rtf_text":
        pages, blocks = parse_rtf(blob)
        return pages, blocks, "none", empty

    if head == "ofd_xml":
        pages, blocks = parse_ofd(blob)
        return pages, blocks, "none", empty

    if head == "image_ocr_planned":
        pages, blocks = provider.ocr_image(blob, lang=ocr_lang)
        return pages, blocks, ocr_ver, empty

    if head in {"pdf_text", "pdf_render"}:
        count = pdf_page_count(blob)
        ocr_pages = _ocr_page_set(route, total_pages=count)
        full_ocr = head == "pdf_render" and route.page_routes and set(route.page_routes.values()) == {
            "ocr"
        }
        if full_ocr:
            pages, blocks = provider.ocr_pdf_pages(
                blob,
                list(range(1, count + 1)),
                lang=ocr_lang,
                dpi=ocr_dpi,
            )
            return pages, blocks, ocr_ver, empty

        if not ocr_pages:
            pages, blocks = parse_pdf_text(blob, chars_per_page=chars_per_page)
            return pages, blocks, "none", empty

        text_pages, text_blocks = parse_pdf_text(
            blob,
            ocr_pages=ocr_pages,
            chars_per_page=chars_per_page,
        )
        ocr_result_pages, ocr_blocks = provider.ocr_pdf_pages(
            blob,
            sorted(ocr_pages),
            lang=ocr_lang,
            dpi=ocr_dpi,
        )
        by_no = {p.no: p for p in ocr_result_pages}
        merged_pages: list[Page] = []
        for p in text_pages:
            if p.no in by_no:
                merged_pages.append(by_no[p.no])
            else:
                merged_pages.append(p)
        kept_blocks = [b for b in text_blocks if b.page not in ocr_pages]
        all_blocks = kept_blocks + list(ocr_blocks)
        all_blocks.sort(key=lambda b: (b.page, b.order))
        renumbered: list[Block] = []
        for i, b in enumerate(all_blocks):
            renumbered.append(
                Block(
                    id=f"b_{i + 1}",
                    page=b.page,
                    type=b.type,
                    text=b.text,
                    order=i,
                    bbox=b.bbox,
                    style=dict(b.style),
                    char_span=list(b.char_span) if b.char_span is not None else None,
                )
            )
        return merged_pages, renumbered, ocr_ver, empty

    raise RejectError(ReasonCode.UNSUPPORTED_FORMAT, f"no parser for adapter {head!r}")


def is_stub_ocr(provider: Any) -> bool:
    return isinstance(provider, StubOcrProvider) or (
        getattr(provider, "version", lambda: "")() == "ocr_stub"
    )
