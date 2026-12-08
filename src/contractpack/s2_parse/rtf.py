"""RTF → pages + blocks via striprtf."""

from __future__ import annotations

from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page
from contractpack.s2_parse.plain import parse_plain


def parse_rtf(blob: bytes) -> tuple[list[Page], list[Block]]:
    try:
        from striprtf.striprtf import rtf_to_text
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("striprtf is required for RTF parsing") from exc

    try:
        raw = blob.decode("utf-8")
    except UnicodeDecodeError:
        raw = blob.decode("cp1252", errors="replace")

    text = rtf_to_text(raw) or ""
    pages, blocks = parse_plain(text.encode("utf-8"), adapter="rtf_text", markdown=False)
    # Re-hash page_id against original RTF bytes for identity stability.
    if pages:
        pages[0].page_id = page_id(blob, 1, PARSER_VER, "none")
        pages[0].adapter = "rtf_text"
    return pages, blocks
