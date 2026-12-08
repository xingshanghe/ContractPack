"""DOCX OOXML parser → pages + blocks."""

from __future__ import annotations

import io
from typing import Any

from docx import Document as DocxDocument
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph

from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page


def _heading_level(paragraph: Paragraph) -> int | None:
    style = paragraph.style
    if style is None:
        return None
    name = (style.name or "").lower()
    if "heading" in name:
        for part in name.split():
            if part.isdigit():
                return int(part)
        return 1
    if style.type == WD_STYLE_TYPE.PARAGRAPH:
        # Outline level from style if present.
        try:
            level = style.element.xpath("w:pPr/w:outlineLvl")
            if level:
                return int(level[0].get(qn("w:val"))) + 1
        except Exception:  # noqa: BLE001
            return None
    return None


def _iter_block_items(doc: DocxDocument) -> list[Any]:
    body = doc.element.body
    items: list[Any] = []
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            items.append(Paragraph(child, doc))
        elif child.tag == qn("w:tbl"):
            items.append(DocxTable(child, doc))
    return items


def parse_docx(blob: bytes, *, source_sha_blob: bytes | None = None) -> tuple[list[Page], list[Block]]:
    """Parse DOCX into a single logical page of blocks (W1)."""
    material = source_sha_blob if source_sha_blob is not None else blob
    document = DocxDocument(io.BytesIO(blob))
    blocks: list[Block] = []
    order = 0
    char_cursor = 0

    for item in _iter_block_items(document):
        if isinstance(item, Paragraph):
            text = item.text or ""
            if not text.strip():
                continue
            level = _heading_level(item)
            btype = "heading" if level is not None else "paragraph"
            style: dict[str, Any] = {}
            if level is not None:
                style["h"] = level
            if item.style and item.style.name:
                style["style_name"] = item.style.name
            start = char_cursor
            end = start + len(text)
            blocks.append(
                Block(
                    id=f"b_{order + 1}",
                    page=1,
                    type=btype,
                    text=text,
                    order=order,
                    bbox=None,
                    style=style,
                    char_span=[start, end],
                )
            )
            char_cursor = end + 1
            order += 1
        elif isinstance(item, DocxTable):
            rows_text: list[str] = []
            for row in item.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                rows_text.append(" | ".join(cells))
            text = "\n".join(rows_text)
            if not text.strip():
                continue
            start = char_cursor
            end = start + len(text)
            blocks.append(
                Block(
                    id=f"b_{order + 1}",
                    page=1,
                    type="table",
                    text=text,
                    order=order,
                    bbox=None,
                    style={"rows": len(item.rows), "cols": len(item.columns)},
                    char_span=[start, end],
                )
            )
            char_cursor = end + 1
            order += 1

    coverage = 1.0 if blocks else 0.0
    status = "ok" if blocks else "failed"
    reason = "page_ok" if blocks else "empty_text"
    page = Page(
        no=1,
        width=595.0,
        height=842.0,
        status=status,  # type: ignore[arg-type]
        adapter="docx_ooxml",
        coverage=coverage,
        page_id=page_id(material, 1, PARSER_VER, "none"),
        reason_code=reason,
    )
    return [page], blocks
