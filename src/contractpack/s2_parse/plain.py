"""Plain text / Markdown → pages + blocks."""

from __future__ import annotations

import re

from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def parse_plain(
    blob: bytes,
    *,
    adapter: str = "plain_text",
    markdown: bool = False,
) -> tuple[list[Page], list[Block]]:
    try:
        text = blob.decode("utf-8")
    except UnicodeDecodeError:
        text = blob.decode("utf-8", errors="replace")

    blocks: list[Block] = []
    order = 0
    char_cursor = 0

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue

        style: dict[str, object] = {}
        btype = "paragraph"
        content = line.strip()

        if markdown:
            m = _MD_HEADING.match(line.strip())
            if m:
                btype = "heading"
                style["h"] = len(m.group(1))
                content = m.group(2).strip()

        start = char_cursor
        end = start + len(content)
        blocks.append(
            Block(
                id=f"b_{order + 1}",
                page=1,
                type=btype,
                text=content,
                order=order,
                bbox=None,
                style=style,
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
        adapter=adapter,
        coverage=coverage,
        page_id=page_id(blob, 1, PARSER_VER, "none"),
        reason_code=reason,
    )
    return [page], blocks
