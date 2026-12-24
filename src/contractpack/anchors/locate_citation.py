"""Citation chips and derived package-line labels for locate hits."""

from __future__ import annotations

from typing import Any

from contractpack.anchors.quote import QUOTE_EXACT_MAX


def line_info(pkg: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    """Derive extracted-block start/end. Source-file lines are not stored."""
    blocks = [b for b in (pkg.get("blocks") or []) if isinstance(b, dict)]
    indices = _overlapping_indices(blocks, item)
    start_idx = indices[0] if indices else None
    end_idx = indices[-1] if indices else None
    start_block = blocks[start_idx] if start_idx is not None else None
    end_block = blocks[end_idx] if end_idx is not None else None
    start_line = _package_line(start_block, start_idx) if start_block is not None else None
    end_line = _package_line(end_block, end_idx) if end_block is not None else None
    block_start = (start_block or {}).get("id") or item.get("block_id")
    block_end = (end_block or {}).get("id") or block_start
    pages = sorted(
        {
            int(blocks[idx]["page"])
            for idx in indices
            if isinstance(blocks[idx].get("page"), int)
        }
    )
    if not pages:
        pages = sorted({int(p) for p in (item.get("pages") or []) if isinstance(p, int)})
    start_page = pages[0] if pages else item.get("page")
    end_page = pages[-1] if pages else item.get("page")
    return {
        "start": start_line,
        "end": end_line,
        "page_start": _page_local_line(blocks, start_idx) if start_idx is not None else None,
        "page_end": _page_local_line(blocks, end_idx) if end_idx is not None else None,
        "source": None,
        "kind": "extracted_block",
        "block_id": str(block_start) if block_start else None,
        "block_start": str(block_start) if block_start else None,
        "block_end": str(block_end) if block_end else None,
        "start_page": start_page if isinstance(start_page, int) else None,
        "end_page": end_page if isinstance(end_page, int) else None,
        "pages": pages,
    }


def citation_payload(
    pkg: dict[str, Any],
    item: dict[str, Any],
    hit_id: str,
    snippet: str,
    line: dict[str, Any],
) -> dict[str, Any]:
    """Default chip plus alternate labels the frontend may choose from."""
    start_page = line.get("start_page") if line.get("start_page") is not None else item.get("page")
    end_page = line.get("end_page") if line.get("end_page") is not None else start_page
    page_token = _page_range_token(start_page, end_page)
    char = item.get("char")
    label = _default_label(item, line, page_token, char, snippet, hit_id)
    source = _basename(str((pkg.get("document") or {}).get("source") or ""))
    if item.get("clause_key"):
        kind = "clause_page"
    elif isinstance(char, list) and len(char) == 2:
        kind = "page_char"
    else:
        kind = "block"
    return {
        "label": label,
        "ref": hit_id,
        "quote": snippet[:QUOTE_EXACT_MAX],
        "kind": kind,
        "labels": _citation_labels(item, line, hit_id, snippet, source, page_token, start_page, char),
        "span": _span_endpoints(item, line),
    }


def _default_label(
    item: dict[str, Any],
    line: dict[str, Any],
    page_token: str,
    char: Any,
    snippet: str,
    hit_id: str,
) -> str:
    parts: list[str] = []
    if item.get("clause_key"):
        parts.append(str(item["clause_key"]))
    elif item.get("block_id"):
        parts.append(
            _block_range_token(line.get("block_start") or item.get("block_id"), line.get("block_end"))
        )
    elif item.get("slot_id"):
        parts.append(str(item["slot_id"]))
    if page_token:
        parts.append(page_token)
    if isinstance(char, list) and len(char) == 2 and not item.get("clause_key"):
        parts.append(f"{char[0]}-{char[1]}")
    return " · ".join(parts) if parts else (snippet[:40] or hit_id)


def _citation_labels(
    item: dict[str, Any],
    line: dict[str, Any],
    hit_id: str,
    snippet: str,
    source: str,
    page_token: str,
    start_page: Any,
    char: Any,
) -> dict[str, str]:
    labels: dict[str, str] = {"hit": hit_id}
    if item.get("clause_key") and page_token:
        labels["clause_page"] = f"{item['clause_key']} · {page_token}"
    elif item.get("clause_key"):
        labels["clause_page"] = str(item["clause_key"])
    if source and page_token:
        labels["file_page"] = f"{source}:{page_token}"
    pages = line.get("pages") if line.get("pages") else item.get("pages")
    multi_page = bool(pages) and len(pages) > 1
    if isinstance(char, list) and len(char) == 2:
        if not multi_page:
            labels["page_char"] = (
                f"p{start_page}:{char[0]}-{char[1]}" if start_page is not None else f"{char[0]}-{char[1]}"
            )
        if source:
            labels["file_char"] = f"{source}:{char[0]}-{char[1]}"
    block_token = _block_range_token(
        line.get("block_start") or item.get("block_id") or line.get("block_id"),
        line.get("block_end"),
    )
    if block_token:
        labels["block"] = block_token
    if line.get("start") is not None:
        line_token = _line_range_token(line.get("start"), line.get("end"))
        labels["package_line"] = f"{source}:{line_token}" if source else line_token
    if snippet:
        labels["quote"] = snippet[:QUOTE_EXACT_MAX]
    return labels


def _span_endpoints(item: dict[str, Any], line: dict[str, Any]) -> dict[str, Any]:
    char = item.get("char")
    start_char = int(char[0]) if isinstance(char, list) and len(char) == 2 else None
    end_char = int(char[1]) if isinstance(char, list) and len(char) == 2 else None
    start = {
        "page": line.get("start_page") if line.get("start_page") is not None else item.get("page"),
        "char": start_char,
        "line": line.get("start"),
        "block_id": line.get("block_start") or line.get("block_id") or item.get("block_id"),
    }
    end = {
        "page": line.get("end_page") if line.get("end_page") is not None else start["page"],
        "char": end_char,
        "line": line.get("end") if line.get("end") is not None else line.get("start"),
        "block_id": line.get("block_end") or start["block_id"],
    }
    return {
        "start": {k: v for k, v in start.items() if v is not None},
        "end": {k: v for k, v in end.items() if v is not None},
    }


def _basename(source: str) -> str:
    if not source:
        return ""
    return source.replace("\\", "/").rsplit("/", 1)[-1]


def _package_line(block: dict[str, Any] | None, idx: int | None) -> int | None:
    if block is None or idx is None:
        return None
    order = block.get("order")
    return int(order) + 1 if isinstance(order, int) else idx + 1


def _page_local_line(blocks: list[dict[str, Any]], idx: int) -> int:
    page = blocks[idx].get("page")
    return 1 + sum(1 for b in blocks[:idx] if b.get("page") == page)


def _page_range_token(start: Any, end: Any) -> str:
    if start is None:
        return ""
    if end is None or end == start:
        return f"p{start}"
    return f"p{start}-{end}"


def _line_range_token(start: Any, end: Any) -> str:
    if end is None or end == start:
        return f"L{start}"
    return f"L{start}-{end}"


def _block_range_token(start: Any, end: Any) -> str:
    if not start:
        return ""
    if not end or end == start:
        return str(start)
    return f"{start}-{end}"


def _overlapping_indices(blocks: list[dict[str, Any]], item: dict[str, Any]) -> list[int]:
    char = item.get("char")
    if isinstance(char, list) and len(char) == 2:
        try:
            start, end = int(char[0]), int(char[1])
        except (TypeError, ValueError):
            start = end = None
        if start is not None and end is not None:
            hits = [
                idx
                for idx, block in enumerate(blocks)
                if _block_overlaps_char(block, start, end)
            ]
            if hits:
                return hits
    block_id = item.get("block_id")
    if block_id:
        for idx, block in enumerate(blocks):
            if str(block.get("id") or "") == str(block_id):
                return [idx]
    page = item.get("page")
    if page is not None and not (isinstance(char, list) and len(char) == 2):
        return [idx for idx, block in enumerate(blocks) if block.get("page") == page][:1]
    return []


def _block_overlaps_char(block: dict[str, Any], start: int, end: int) -> bool:
    span = block.get("char_span")
    if not (isinstance(span, list) and len(span) == 2):
        return False
    try:
        b0, b1 = int(span[0]), int(span[1])
    except (TypeError, ValueError):
        return False
    return b0 < end and start < b1
