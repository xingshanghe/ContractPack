"""OFD (GB/T 33190) zip+XML text extraction → pages + blocks."""

from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict

from contractpack.errors import ReasonCode, RejectError
from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page

_PAGE_DIR_RE = re.compile(r"(?:^|/)Pages?/([^/]+)/", re.I)


def _local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    if ":" in tag:
        return tag.split(":", 1)[-1]
    return tag


def _text_codes(root: ET.Element) -> list[str]:
    out: list[str] = []
    for el in root.iter():
        if _local(el.tag) != "TextCode":
            continue
        text = "".join(el.itertext()).strip()
        if text:
            out.append(text)
    return out


def _page_key(name: str) -> str:
    m = _PAGE_DIR_RE.search(name.replace("\\", "/"))
    if m:
        return m.group(1)
    # Fall back to containing folder or file stem.
    parts = name.replace("\\", "/").split("/")
    for i, part in enumerate(parts):
        if part.lower() == "content.xml" and i > 0:
            return parts[i - 1]
    return name


def _page_sort_key(key: str) -> tuple[str, int]:
    m = re.search(r"(\d+)$", key)
    if m:
        return (key[: m.start()], int(m.group(1)))
    return (key, -1)


def parse_ofd(blob: bytes) -> tuple[list[Page], list[Block]]:
    if not blob.startswith(b"PK"):
        raise RejectError(ReasonCode.UNSUPPORTED_FORMAT, "OFD must be a ZIP package")

    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as exc:
        raise RejectError(ReasonCode.CORRUPT_FILE, "OFD ZIP is corrupt") from exc

    with zf:
        names = zf.namelist()
        if not any(n.endswith("OFD.xml") or n == "OFD.xml" for n in names):
            raise RejectError(ReasonCode.UNSUPPORTED_FORMAT, "OFD.xml missing")

        # Collect TextCode by page folder order.
        by_page: dict[str, list[str]] = defaultdict(list)
        content_names = [
            n
            for n in names
            if n.lower().endswith("content.xml") or n.lower().endswith("/content.xml")
        ]
        if not content_names:
            # Scan any XML for TextCode (some exporters nest oddly).
            content_names = [n for n in names if n.lower().endswith(".xml")]

        for name in sorted(content_names):
            if name.endswith("OFD.xml") or name.endswith("Document.xml"):
                # Still allow Document.xml scan only if no Content.xml existed.
                if any(c.lower().endswith("content.xml") for c in content_names):
                    if not name.lower().endswith("content.xml"):
                        continue
            try:
                raw = zf.read(name)
            except KeyError:
                continue
            try:
                root = ET.fromstring(raw)
            except ET.ParseError:
                continue
            texts = _text_codes(root)
            if not texts:
                continue
            by_page[_page_key(name)].extend(texts)

    pages: list[Page] = []
    blocks: list[Block] = []
    order = 0
    global_char = 0

    page_keys = sorted(by_page.keys(), key=_page_sort_key)
    if not page_keys:
        page = Page(
            no=1,
            width=595.0,
            height=842.0,
            status="failed",
            adapter="ofd_xml",
            coverage=0.0,
            page_id=page_id(blob, 1, PARSER_VER, "none"),
            reason_code="empty_text",
        )
        return [page], []

    for page_no, key in enumerate(page_keys, start=1):
        lines = by_page[key]
        page_blocks: list[Block] = []
        for line in lines:
            start = global_char
            end = start + len(line)
            page_blocks.append(
                Block(
                    id=f"b_{order + 1}",
                    page=page_no,
                    type="paragraph",
                    text=line,
                    order=order,
                    bbox=None,
                    style={"source": "ofd"},
                    char_span=[start, end],
                )
            )
            global_char = end + 1
            order += 1

        status = "ok" if page_blocks else "failed"
        reason = "page_ok" if page_blocks else "empty_text"
        pages.append(
            Page(
                no=page_no,
                width=595.0,
                height=842.0,
                status=status,  # type: ignore[arg-type]
                adapter="ofd_xml",
                coverage=1.0 if page_blocks else 0.0,
                page_id=page_id(blob, page_no, PARSER_VER, "none"),
                reason_code=reason,
            )
        )
        blocks.extend(page_blocks)

    return pages, blocks
