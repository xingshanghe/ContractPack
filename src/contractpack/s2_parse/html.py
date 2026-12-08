"""HTML DOM text extraction → pages + blocks."""

from __future__ import annotations

from html.parser import HTMLParser

from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page

_SKIP = {"script", "style", "noscript", "template", "head", "title"}
_BLOCKISH = {"p", "div", "section", "article", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6"}
_HEADING = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.chunks: list[tuple[str, str, dict[str, object]]] = []
        self._skip_depth = 0
        self._tag_stack: list[str] = []
        self._buf: list[str] = []
        self._pending_type = "paragraph"
        self._pending_style: dict[str, object] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _SKIP:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "br":
            self._flush()
            return
        if tag in _BLOCKISH:
            self._flush()
            if tag in _HEADING:
                self._pending_type = "heading"
                self._pending_style = {"h": _HEADING[tag]}
            elif tag == "tr":
                self._pending_type = "table"
                self._pending_style = {}
            else:
                self._pending_type = "paragraph"
                self._pending_style = {}
        self._tag_stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP and self._skip_depth:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag in _BLOCKISH:
            self._flush()
        if self._tag_stack and self._tag_stack[-1] == tag:
            self._tag_stack.pop()
        elif tag in self._tag_stack:
            while self._tag_stack and self._tag_stack[-1] != tag:
                self._tag_stack.pop()
            if self._tag_stack:
                self._tag_stack.pop()

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if data:
            self._buf.append(data)

    def _flush(self) -> None:
        text = "".join(self._buf)
        self._buf.clear()
        text = " ".join(text.split())
        if not text:
            self._pending_type = "paragraph"
            self._pending_style = {}
            return
        self.chunks.append((self._pending_type, text, dict(self._pending_style)))
        self._pending_type = "paragraph"
        self._pending_style = {}


def parse_html(blob: bytes) -> tuple[list[Page], list[Block]]:
    try:
        raw = blob.decode("utf-8")
    except UnicodeDecodeError:
        raw = blob.decode("utf-8", errors="replace")

    extractor = _TextExtractor()
    extractor.feed(raw)
    extractor.close()
    extractor._flush()

    blocks: list[Block] = []
    char_cursor = 0
    for order, (btype, text, style) in enumerate(extractor.chunks):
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

    coverage = 1.0 if blocks else 0.0
    status = "ok" if blocks else "failed"
    reason = "page_ok" if blocks else "empty_text"
    page = Page(
        no=1,
        width=595.0,
        height=842.0,
        status=status,  # type: ignore[arg-type]
        adapter="html_dom",
        coverage=coverage,
        page_id=page_id(blob, 1, PARSER_VER, "none"),
        reason_code=reason,
    )
    return [page], blocks
