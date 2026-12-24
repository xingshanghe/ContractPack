"""Canonical locate payload for upstream renderers (hard + soft anchors)."""

from __future__ import annotations

import copy
from typing import Any

from contractpack.anchors.quote import (
    COORD_PDF_USER_SPACE,
    QUOTE_EXACT_MAX,
    quote_from_region,
)
from contractpack.anchors.resolve import resolve_anchor
from contractpack.anchors.locate_citation import citation_payload, line_info
from contractpack.anchors.locate_lookup import (
    block_id_for_span,
    clause_key_for_block,
    find_block,
    find_clause,
    find_slot_by_hit,
    slot_haystack,
)
from contractpack.anchors.spanmap import (
    clause_local_for_package_char,
    clause_package_range,
    span_containing_package_char,
)

LOCATION_SCHEMA = "cp.location/1.0"

RENDER_POLICY: dict[str, Any] = {
    "coord_policy": "file_space",
    "forbid_screen_pixels": True,
    "priority": ["clause_key", "quote", "page_char", "bbox"],
    "viewer": "pdfjs_or_snapshot",
}


def locate(
    pkg: dict[str, Any],
    *,
    exact: str | None = None,
    prefix: str = "",
    suffix: str = "",
    page: int | None = None,
    char: list[int] | tuple[int, int] | None = None,
    clause_key: str | None = None,
    slot_id: str | None = None,
    block_id: str | None = None,
) -> dict[str, Any]:
    """Resolve selectors into a renderer-ready location envelope.

    At least one of ``exact``, ``clause_key``, ``slot_id``, ``block_id``,
    or ``char`` is required. Multiple hits stay ``ambiguous`` — never silently picked.
    """
    char_list, char_error = _parse_char(char)
    if char_error:
        return {
            "ok": False,
            "error": char_error,
            "schema": LOCATION_SCHEMA,
            "query": {"char": char},
        }
    if page is not None:
        try:
            page = int(page)
        except (TypeError, ValueError):
            return {
                "ok": False,
                "error": "page must be an integer",
                "schema": LOCATION_SCHEMA,
                "query": {"page": page},
            }
        if page < 1:
            return {
                "ok": False,
                "error": "page must be >= 1",
                "schema": LOCATION_SCHEMA,
                "query": {"page": page},
            }
    query = _query_dict(
        exact=exact,
        prefix=prefix,
        suffix=suffix,
        page=page,
        char=char_list,
        clause_key=clause_key,
        slot_id=slot_id,
        block_id=block_id,
    )
    if not _has_selector(query):
        return {
            "ok": False,
            "error": "at least one selector is required: exact, clause_key, slot_id, block_id, or char",
            "schema": LOCATION_SCHEMA,
            "query": query,
        }

    raw_hits = _collect_hits(pkg, query)
    merged = _merge_hits(raw_hits)
    hits = [_to_location_hit(pkg, item) for item in merged]
    if not hits:
        status = "unresolved"
    elif len(hits) == 1:
        status = "exact"
    else:
        status = "ambiguous"
    return {
        "ok": True,
        "schema": LOCATION_SCHEMA,
        "package_id": pkg.get("package_id"),
        "package_hash": pkg.get("package_hash"),
        "document": _document_view(pkg),
        "query": query,
        "status": status,
        "count": len(hits),
        "hits": hits,
        "render": copy.deepcopy(RENDER_POLICY),
    }


def _parse_char(char: Any) -> tuple[list[int] | None, str | None]:
    if char is None:
        return None, None
    if not (isinstance(char, (list, tuple)) and len(char) == 2):
        return None, "char must be [start, end]"
    try:
        start, end = int(char[0]), int(char[1])
    except (TypeError, ValueError):
        return None, "char must be [start, end]"
    if start < 0 or end <= start:
        return None, "char must satisfy 0 <= start < end"
    return [start, end], None


def _query_dict(**kwargs: Any) -> dict[str, Any]:
    exact = kwargs.get("exact")
    return {
        "exact": (str(exact).strip() if exact is not None else None) or None,
        "prefix": (str(kwargs.get("prefix") or "") or None),
        "suffix": (str(kwargs.get("suffix") or "") or None),
        "page": kwargs.get("page"),
        "char": kwargs.get("char"),
        "clause_key": (str(kwargs.get("clause_key")).strip() if kwargs.get("clause_key") else None),
        "slot_id": (str(kwargs.get("slot_id")).strip() if kwargs.get("slot_id") else None),
        "block_id": (str(kwargs.get("block_id")).strip() if kwargs.get("block_id") else None),
    }


def _has_selector(query: dict[str, Any]) -> bool:
    return bool(
        query.get("exact")
        or query.get("clause_key")
        or query.get("slot_id")
        or query.get("block_id")
        or query.get("char")
    )


def _document_view(pkg: dict[str, Any]) -> dict[str, Any]:
    doc = pkg.get("document") or {}
    pages = []
    for entry in doc.get("page_map") or []:
        if not isinstance(entry, dict):
            continue
        pages.append(
            {
                "page": entry.get("page") or entry.get("no"),
                "width": entry.get("width"),
                "height": entry.get("height"),
                "status": entry.get("status"),
            }
        )
    return {
        "doc_id": doc.get("doc_id"),
        "source": doc.get("source"),
        "format": doc.get("format"),
        "pages": doc.get("pages"),
        "page_map": pages,
    }


def _collect_hits(pkg: dict[str, Any], query: dict[str, Any]) -> list[dict[str, Any]]:
    page = query.get("page") if isinstance(query.get("page"), int) else None
    hits: list[dict[str, Any]] = []
    if query.get("exact"):
        resolved = resolve_anchor(
            pkg,
            exact=str(query["exact"]),
            prefix=str(query.get("prefix") or ""),
            suffix=str(query.get("suffix") or ""),
            page=page,
            clause_key=query.get("clause_key"),
        )
        for hit in resolved.hits:
            hits.append(_enrich_resolve_hit(pkg, hit.to_dict(), str(query["exact"])))
    elif query.get("clause_key"):
        hits.extend(_hits_from_clause_key(pkg, str(query["clause_key"]), page))
    elif query.get("slot_id"):
        hits.extend(_hits_from_slot_id(pkg, str(query["slot_id"]), page))
    elif query.get("block_id"):
        hits.extend(_hits_from_block_id(pkg, str(query["block_id"]), page))
    elif query.get("char"):
        hits.extend(_hits_from_char(pkg, query["char"], page))
    return _filter_hits(pkg, hits, query)


def _filter_hits(
    pkg: dict[str, Any], hits: list[dict[str, Any]], query: dict[str, Any]
) -> list[dict[str, Any]]:
    page = query.get("page")
    if isinstance(page, int):
        hits = [h for h in hits if h.get("page") == page]
    clause_key = query.get("clause_key")
    if clause_key:
        clause = find_clause(pkg, str(clause_key))
        key = str((clause or {}).get("key") or clause_key)
        hits = [h for h in hits if h.get("clause_key") in {key, clause_key}]
    slot_id = query.get("slot_id")
    if slot_id:
        slot = next((s for s in (pkg.get("slots") or []) if str(s.get("id") or "") == slot_id), None)
        if slot is None:
            return []
        hits = [{**h, "slot_id": slot_id} for h in hits if _hit_matches_slot(h, slot)]
    block_id = query.get("block_id")
    if block_id:
        block = find_block(pkg, str(block_id))
        if block is None:
            return []
        hits = [{**h, "block_id": str(block_id)} for h in hits if _hit_matches_block(h, block)]
    char = query.get("char")
    if isinstance(char, list) and len(char) == 2:
        start, end = int(char[0]), int(char[1])
        hits = [h for h in hits if _hit_overlaps_char(h, start, end)]
    return hits


def _hit_overlaps_char(hit: dict[str, Any], start: int, end: int) -> bool:
    char = hit.get("char")
    if not (isinstance(char, list) and len(char) == 2):
        return False
    return int(char[0]) < end and start < int(char[1])


def _hit_matches_slot(hit: dict[str, Any], slot: dict[str, Any]) -> bool:
    if hit.get("slot_id") and hit.get("slot_id") == slot.get("id"):
        return True
    span = slot.get("span") if isinstance(slot.get("span"), dict) else {}
    char = span.get("char")
    if isinstance(char, list) and len(char) == 2:
        return _hit_overlaps_char(hit, int(char[0]), int(char[1]))
    value = str(slot.get("value") or "")
    haystack = str(hit.get("haystack") or hit.get("text") or "")
    return bool(value) and value in haystack


def _hit_matches_block(hit: dict[str, Any], block: dict[str, Any]) -> bool:
    if hit.get("block_id") and hit.get("block_id") == block.get("id"):
        return True
    bspan = block.get("char_span")
    if isinstance(bspan, list) and len(bspan) == 2:
        return _hit_overlaps_char(hit, int(bspan[0]), int(bspan[1]))
    return False


def _hits_from_clause_key(
    pkg: dict[str, Any], clause_key: str, page: int | None
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for clause in pkg.get("clauses") or []:
        if clause.get("key") != clause_key and clause.get("uid") != clause_key:
            continue
        text = str(clause.get("text") or "")
        spans = [span for span in (clause.get("spans") or []) if isinstance(span, dict)]
        if page is not None and spans and not any(span.get("page") == page for span in spans):
            return []
        page_spans = [span for span in spans if page is None or span.get("page") == page]
        span0 = page_spans[0] if page_spans else (spans[0] if spans else {})
        union = dict(span0)
        starts: list[int] = []
        ends: list[int] = []
        for span in page_spans or spans:
            char = span.get("char")
            if isinstance(char, list) and len(char) == 2:
                starts.append(int(char[0]))
                ends.append(int(char[1]))
        if starts:
            union["char"] = [min(starts), max(ends)]
        elif clause_package_range(clause) is not None:
            union["char"] = clause_package_range(clause)
        pages = {span.get("page") for span in (page_spans or spans) if span.get("page") is not None}
        if len(page_spans or spans) != 1:
            union.pop("bbox", None)
            union.pop("coord_space", None)
        if page is not None:
            union["page"] = page
        char_for_block = union.get("char") if isinstance(union.get("char"), list) else None
        block_id = None
        if char_for_block is not None:
            block_id = block_id_for_span(
                pkg, {"page": union.get("page"), "char": char_for_block}
            )
        local_start, local_end, exact = _clause_fragment_slice(clause, text, page, starts, ends)
        item = _span_item(
            source="clause",
            text=text,
            span=union,
            clause_key=str(clause.get("key") or "") or None,
            block_id=block_id,
            exact=exact,
            local_start=local_start,
            local_end=local_end,
        )
        item["pages"] = sorted(p for p in pages if isinstance(p, int))
        out.append(item)
        break
    return out


def _clause_fragment_slice(
    clause: dict[str, Any],
    text: str,
    page: int | None,
    starts: list[int],
    ends: list[int],
) -> tuple[int, int, str]:
    local_start = 0
    local_end = len(text)
    exact = text[:QUOTE_EXACT_MAX]
    if page is None or not starts:
        return local_start, local_end, exact
    mapped_start = clause_local_for_package_char(clause, min(starts))
    mapped_end = clause_local_for_package_char(clause, max(ends))
    if mapped_start is None or mapped_end is None:
        return local_start, local_end, exact
    local_start = mapped_start
    local_end = min(len(text), mapped_end)
    exact = text[local_start:local_end][:QUOTE_EXACT_MAX] or exact
    return local_start, local_end, exact


def _hits_from_slot_id(
    pkg: dict[str, Any], slot_id: str, page: int | None
) -> list[dict[str, Any]]:
    for slot in pkg.get("slots") or []:
        if str(slot.get("id") or "") != slot_id:
            continue
        span = slot.get("span") if isinstance(slot.get("span"), dict) else {}
        if page is not None and span.get("page") != page:
            return []
        value = str(slot.get("value") or "")
        clause_key, block_id = _normalize_slot_clause(pkg, slot)
        haystack, local_start = slot_haystack(pkg, slot, value)
        return [
            _span_item(
                source="slot",
                text=haystack or value,
                span=span,
                clause_key=clause_key,
                block_id=block_id,
                slot_id=slot_id,
                exact=value[:QUOTE_EXACT_MAX] or haystack[:QUOTE_EXACT_MAX],
                local_start=local_start,
                local_end=local_start + len(value) if value else local_start,
            )
        ]
    return []


def _hits_from_block_id(
    pkg: dict[str, Any], block_id: str, page: int | None
) -> list[dict[str, Any]]:
    for block in pkg.get("blocks") or []:
        if str(block.get("id") or "") != block_id:
            continue
        if page is not None and block.get("page") != page:
            return []
        text = str(block.get("text") or "")
        span = {
            "page": block.get("page"),
            "char": block.get("char_span"),
            "bbox": block.get("bbox"),
            "coord_space": block.get("coord_space"),
        }
        return [
            _span_item(
                source="block",
                text=text,
                span=span,
                block_id=block_id,
                clause_key=clause_key_for_block(pkg, block),
                exact=text[:QUOTE_EXACT_MAX],
                local_start=0,
                local_end=len(text),
            )
        ]
    return []


def _hits_from_char(
    pkg: dict[str, Any], char: list[int], page: int | None
) -> list[dict[str, Any]]:
    start, end = int(char[0]), int(char[1])
    out: list[dict[str, Any]] = []
    for clause in pkg.get("clauses") or []:
        pkg_range = clause_package_range(clause)
        if pkg_range is None or not (pkg_range[0] <= start and end <= pkg_range[1]):
            continue
        span = span_containing_package_char(clause, start) or {}
        if page is not None and span.get("page") != page:
            continue
        text = str(clause.get("text") or "")
        local = clause_local_for_package_char(clause, start)
        if local is None:
            continue
        local_end = min(len(text), local + max(0, end - start))
        out.append(
            _span_item(
                source="clause",
                text=text,
                span={**span, "char": [start, end]},
                clause_key=str(clause.get("key") or "") or None,
                block_id=block_id_for_span(pkg, {"page": span.get("page"), "char": [start, end]}),
                exact=text[local:local_end] or text[:QUOTE_EXACT_MAX],
                local_start=local,
                local_end=local_end,
            )
        )
    if out:
        return out
    for block in pkg.get("blocks") or []:
        bspan = block.get("char_span")
        if not (isinstance(bspan, list) and len(bspan) == 2):
            continue
        if page is not None and block.get("page") != page:
            continue
        if int(bspan[0]) <= start and end <= int(bspan[1]):
            text = str(block.get("text") or "")
            local = max(0, start - int(bspan[0]))
            local_end = min(len(text), local + max(0, end - start))
            out.append(
                _span_item(
                    source="block",
                    text=text,
                    span={
                        "page": block.get("page"),
                        "char": [start, end],
                        "bbox": block.get("bbox"),
                        "coord_space": block.get("coord_space"),
                    },
                    block_id=str(block.get("id") or "") or None,
                    clause_key=clause_key_for_block(pkg, block),
                    exact=text[local:local_end] or text[:QUOTE_EXACT_MAX],
                    local_start=local,
                    local_end=local_end,
                )
            )
    return out


def _enrich_resolve_hit(pkg: dict[str, Any], hit: dict[str, Any], exact: str) -> dict[str, Any]:
    source = str(hit.get("source") or "")
    clause_key = hit.get("clause_key")
    block_id = hit.get("block_id")
    text = ""
    local_start = 0
    span = {
        "page": hit.get("page"),
        "char": hit.get("char"),
        "bbox": hit.get("bbox"),
        "coord_space": hit.get("coord_space"),
    }
    if source == "clause" and clause_key:
        clause = find_clause(pkg, str(clause_key))
        text = str((clause or {}).get("text") or "")
        if hit.get("char"):
            mapped = clause_local_for_package_char(clause, int(hit["char"][0]))
            if mapped is not None:
                local_start = mapped
            span_src = span_containing_package_char(clause, int(hit["char"][0])) or {}
            if span_src:
                span["page"] = span_src.get("page", span.get("page"))
                if span_src.get("bbox") is not None:
                    span["bbox"] = span_src.get("bbox")
                    span["coord_space"] = span_src.get("coord_space") or span.get("coord_space")
        elif text:
            found = text.find(exact)
            local_start = found if found >= 0 else 0
        block_id = block_id or block_id_for_span(pkg, span)
    elif source == "block" and block_id:
        block = find_block(pkg, str(block_id))
        text = str((block or {}).get("text") or "")
        bspan = (block or {}).get("char_span")
        if isinstance(bspan, list) and hit.get("char"):
            local_start = max(0, int(hit["char"][0]) - int(bspan[0]))
        elif text:
            found = text.find(exact)
            local_start = found if found >= 0 else 0
        if not clause_key:
            clause_key = clause_key_for_block(pkg, block or {})
        if block and block.get("bbox") is not None:
            span["bbox"] = block.get("bbox")
            span["coord_space"] = span.get("coord_space") or block.get("coord_space")
    elif source == "slot":
        slot = find_slot_by_hit(pkg, hit, exact)
        if slot:
            hit = {**hit, "slot_id": slot.get("id")}
            clause_key, slot_block = _normalize_slot_clause(pkg, slot)
            block_id = block_id or slot_block
            value = str(slot.get("value") or exact)
            text, _value_start = slot_haystack(pkg, slot, value)
            if not text:
                text = value
            found = text.find(exact) if exact else -1
            local_start = found if found >= 0 else 0
            if isinstance(slot.get("span"), dict):
                span = {**slot["span"], **{k: v for k, v in span.items() if v is not None}}
                if hit.get("char"):
                    span["char"] = hit.get("char")
    local_end = local_start + len(exact)
    return _span_item(
        source=source,
        text=text or exact,
        span=span,
        clause_key=str(clause_key) if clause_key else None,
        block_id=str(block_id) if block_id else None,
        slot_id=str(hit.get("slot_id")) if hit.get("slot_id") else None,
        exact=exact,
        local_start=local_start,
        local_end=local_end,
    )


def _span_item(
    *,
    source: str,
    text: str,
    span: dict[str, Any],
    exact: str,
    local_start: int,
    local_end: int,
    clause_key: str | None = None,
    block_id: str | None = None,
    slot_id: str | None = None,
) -> dict[str, Any]:
    char = span.get("char")
    char_list = list(char) if isinstance(char, list) and len(char) == 2 else None
    bbox = span.get("bbox")
    bbox_list = None
    if isinstance(bbox, list) and len(bbox) == 4:
        try:
            bbox_list = [float(x) for x in bbox]
        except (TypeError, ValueError):
            bbox_list = None
    coord = span.get("coord_space") if isinstance(span.get("coord_space"), str) else None
    quote = quote_from_region(text, local_start, local_end) if text else None
    if quote is None and exact:
        quote = {"exact": exact[:QUOTE_EXACT_MAX]}
    page = span.get("page") if isinstance(span.get("page"), int) else None
    return {
        "source": source,
        "clause_key": clause_key,
        "block_id": block_id,
        "slot_id": slot_id,
        "page": page,
        "char": char_list,
        "bbox": bbox_list,
        "coord_space": coord,
        "exact": exact,
        "text": (text[local_start:local_end] if text else exact) or exact,
        "quote": quote,
        "haystack": text,
    }


def _merge_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for hit in hits:
        placed = False
        for idx, group in enumerate(groups):
            if _same_locus(group, hit):
                groups[idx] = _merge_pair(group, hit)
                placed = True
                break
        if not placed:
            groups.append(dict(hit))
    return groups


def _normalize_slot_clause(
    pkg: dict[str, Any], slot: dict[str, Any]
) -> tuple[str | None, str | None]:
    raw = str(slot.get("clause") or "") or None
    block_id = None
    clause_key = raw
    if raw and raw.startswith("block:"):
        block_id = raw.split(":", 1)[1] or None
        block = find_block(pkg, block_id or "")
        clause_key = clause_key_for_block(pkg, block or {}) if block else None
    return clause_key, block_id


def _same_locus(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a.get("page") and b.get("page") and a.get("page") != b.get("page"):
        return False
    ak = a.get("clause_key") if not str(a.get("clause_key") or "").startswith("block:") else None
    bk = b.get("clause_key") if not str(b.get("clause_key") or "").startswith("block:") else None
    if ak and bk and ak != bk:
        return False
    ac, bc = a.get("char"), b.get("char")
    if isinstance(ac, list) and isinstance(bc, list) and len(ac) == 2 and len(bc) == 2:
        return (int(ac[0]) < int(bc[1]) and int(bc[0]) < int(ac[1])) or ac == bc
    if (
        a.get("exact")
        and a.get("exact") == b.get("exact")
        and a.get("page") == b.get("page")
        and a.get("char")
        and b.get("char")
    ):
        return True
    return False


def _merge_pair(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    rank = {"clause": 3, "slot": 2, "block": 1}
    primary, secondary = (a, b) if rank.get(a.get("source"), 0) >= rank.get(b.get("source"), 0) else (b, a)
    out = dict(primary)
    for key in ("clause_key", "block_id", "slot_id", "bbox", "coord_space", "page", "quote"):
        if not out.get(key) and secondary.get(key):
            out[key] = secondary[key]
    # Prefer the tighter char span (snippet over whole clause/block).
    ac, bc = primary.get("char"), secondary.get("char")
    if isinstance(ac, list) and isinstance(bc, list) and len(ac) == 2 and len(bc) == 2:
        if (int(bc[1]) - int(bc[0])) < (int(ac[1]) - int(ac[0])):
            out["char"] = list(bc)
            if secondary.get("text"):
                out["text"] = secondary["text"]
            if secondary.get("quote"):
                out["quote"] = secondary["quote"]
            if secondary.get("exact"):
                out["exact"] = secondary["exact"]
    if secondary.get("haystack") and (
        not out.get("haystack") or len(str(secondary.get("haystack"))) > len(str(out.get("haystack")))
    ):
        out["haystack"] = secondary["haystack"]
    out["source"] = primary.get("source")
    return out


def _to_location_hit(pkg: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    page = item.get("page")
    bbox = item.get("bbox")
    coord = item.get("coord_space")
    fmt = str((pkg.get("document") or {}).get("format") or "")
    if bbox and not coord and (fmt == "pdf" or fmt.endswith("pdf")):
        coord = COORD_PDF_USER_SPACE
    page_size = _page_size(pkg, page if isinstance(page, int) else None)
    bbox_norm = _bbox_norm(bbox, page_size, coord) if bbox and page_size else None
    geometry = "block" if bbox else ("page" if page else "none")
    text_prec = "snippet"
    haystack = str(item.get("haystack") or "")
    snippet = str(item.get("text") or item.get("exact") or "")
    if haystack and snippet == haystack:
        text_prec = "clause" if item.get("clause_key") else "block"
    quote = item.get("quote") or ({"exact": snippet[:QUOTE_EXACT_MAX]} if snippet else None)
    prefer = "bbox" if bbox else "quote_search"
    fallback = ["quote_search", "page"] if bbox else ["page"]
    hit_id = _hit_id(item)
    line = line_info(pkg, item)
    if not item.get("block_id") and line.get("block_id"):
        item = {**item, "block_id": line["block_id"]}
    if line.get("pages"):
        item = {**item, "pages": line["pages"]}
    if page is None and line.get("start_page") is not None:
        page = line["start_page"]
    page_end = line.get("end_page")
    hard = {
        "clause_key": item.get("clause_key"),
        "block_id": item.get("block_id"),
        "slot_id": item.get("slot_id"),
        "page": page,
        "page_end": page_end,
        "char": item.get("char"),
        "bbox": bbox,
        "coord_space": coord,
        "page_size": page_size,
        "bbox_norm": bbox_norm,
        "line": line,
    }
    hard = {k: v for k, v in hard.items() if v is not None}
    hit: dict[str, Any] = {
        "hit_id": hit_id,
        "source": item.get("source"),
        "text": snippet,
        "exact": item.get("exact") or snippet,
        "precision": {"text": text_prec, "geometry": geometry},
        "hard": hard,
        "soft": {"quote": quote} if quote else {},
        "anchors_available": _anchors_available(hard, quote),
        "citation": citation_payload(pkg, item, hit_id, snippet, line),
        "render": {
            "jump": {"page": page, "clause_key": item.get("clause_key")},
            "highlight": {
                "prefer": prefer,
                "fallback": fallback,
                "bbox_precision": geometry,
            },
            "verify": "quote",
        },
    }
    # Thin aliases kept for existing locate_anchor consumers.
    for key in ("page", "char", "bbox", "coord_space", "clause_key", "block_id"):
        if item.get(key) is not None:
            hit[key] = item.get(key)
    return hit


def _hit_id(item: dict[str, Any]) -> str:
    char = item.get("char") or ["", ""]
    return ":".join(
        [
            str(item.get("clause_key") or item.get("block_id") or item.get("slot_id") or "hit"),
            str(item.get("page") or ""),
            f"{char[0]}-{char[1]}",
        ]
    )


def _anchors_available(hard: dict[str, Any], quote: dict[str, Any] | None) -> list[str]:
    names = []
    for key in ("clause_key", "block_id", "slot_id", "page", "char", "bbox"):
        if hard.get(key) is not None:
            names.append(key)
    if quote:
        names.append("quote")
    return names


def _page_size(pkg: dict[str, Any], page: int | None) -> dict[str, Any] | None:
    if page is None:
        return None
    doc = pkg.get("document") or {}
    for entry in doc.get("page_map") or []:
        no = entry.get("page") or entry.get("no")
        if no != page:
            continue
        width, height = entry.get("width"), entry.get("height")
        if width and height:
            fmt = str(doc.get("format") or "")
            origin = "bottom_left" if fmt == "pdf" or fmt.endswith("pdf") else "top_left"
            if fmt in {"docx", "doc", "txt", "md", "html", "rtf"}:
                origin = "top_left"
            return {
                "width": float(width),
                "height": float(height),
                "unit": "pt",
                "origin": origin,
            }
    return None


def _bbox_norm(
    bbox: list[float] | None,
    page_size: dict[str, Any] | None,
    coord_space: str | None,
) -> list[float] | None:
    if not bbox or not page_size:
        return None
    width = float(page_size["width"])
    height = float(page_size["height"])
    if width <= 0 or height <= 0:
        return None
    x0, y0, x1, y1 = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    if coord_space == COORD_PDF_USER_SPACE or page_size.get("origin") == "bottom_left":
        top = (height - y1) / height
        bottom = (height - y0) / height
        return [x0 / width, top, x1 / width, bottom]
    return [x0 / width, y0 / height, x1 / width, y1 / height]
