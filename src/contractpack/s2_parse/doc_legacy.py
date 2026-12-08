"""Legacy binary .doc: LibreOffice convert when available, else silent OLE text fallback."""

from __future__ import annotations

import re

from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page
from contractpack.s2_parse.convert import try_convert_doc_to_docx
from contractpack.s2_parse.docx import parse_docx
from contractpack.s2_parse.plain import parse_plain

# Prefer CJK / letters / digits; drop control-ish runs.
_UTF16_CHUNK = re.compile(
    r"(?:[\u4e00-\u9fff\u3400-\u4dbfA-Za-z0-9"
    r"，。、；：？！“”‘’（）【】《》—…·\-\.\,\;\:\!\?\(\)\[\]\{\}\/％%￥\$€"
    r"\s]{4,})"
)
_ASCII_CHUNK = re.compile(rb"[A-Za-z0-9][A-Za-z0-9 \t\r\n\.,;:\-\(\)/%]{7,}")


def extract_doc_ole_text(blob: bytes) -> str:
    """Best-effort text from OLE/.doc bytes without external tools."""
    parts: list[str] = []

    # UTF-16LE runs (common in WordDocument streams).
    try:
        as_utf16 = blob.decode("utf-16-le", errors="ignore")
        for m in _UTF16_CHUNK.finditer(as_utf16):
            chunk = " ".join(m.group(0).split())
            if chunk:
                parts.append(chunk)
    except Exception:  # noqa: BLE001
        pass

    # ASCII / latin runs as supplement.
    for m in _ASCII_CHUNK.finditer(blob):
        try:
            chunk = m.group(0).decode("ascii", errors="ignore").strip()
        except Exception:  # noqa: BLE001
            continue
        if chunk and chunk not in parts:
            parts.append(chunk)

    # Deduplicate while preserving order; drop very short noise.
    seen: set[str] = set()
    ordered: list[str] = []
    for p in parts:
        if len(p) < 2:
            continue
        if p in seen:
            continue
        seen.add(p)
        ordered.append(p)
    return "\n".join(ordered)


def parse_legacy_doc(blob: bytes) -> tuple[list[Page], list[Block], list[str]]:
    """
    Parse legacy .doc with user-transparent fallback.

    1. LibreOffice → DOCX → parse_docx (best quality, optional)
    2. Else OLE/heuristic text → plain blocks + warning ``doc_ole_fallback``
    """
    converted = try_convert_doc_to_docx(blob)
    if converted is not None:
        try:
            pages, blocks = parse_docx(converted, source_sha_blob=blob)
            return pages, blocks, []
        except Exception:  # noqa: BLE001 — fall through to OLE
            pass

    text = extract_doc_ole_text(blob)
    warnings = ["doc_ole_fallback"]
    if text.strip():
        pages, blocks = parse_plain(
            text.encode("utf-8"),
            adapter="doc_ole",
            markdown=False,
        )
        if pages:
            pages[0].page_id = page_id(blob, 1, PARSER_VER, "none")
            pages[0].adapter = "doc_ole"
        return pages, blocks, warnings

    page = Page(
        no=1,
        width=595.0,
        height=842.0,
        status="failed",
        adapter="doc_ole",
        coverage=0.0,
        page_id=page_id(blob, 1, PARSER_VER, "none"),
        reason_code="empty_text",
    )
    warnings.append("empty_text")
    return [page], [], warnings
