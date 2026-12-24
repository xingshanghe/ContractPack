"""Resolve TextQuote / clause_key anchors inside a Contract Package."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from contractpack.anchors.spanmap import (
    package_char_for_clause_pos,
    span_containing_package_char,
)

ResolveStatus = Literal["exact", "ambiguous", "unresolved"]


@dataclass(frozen=True)
class ResolveHit:
    page: int | None
    char: list[int] | None
    block_id: str | None
    clause_key: str | None
    bbox: list[float] | None
    coord_space: str | None
    exact: str
    source: str  # clause | block | slot

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "source": self.source,
            "exact": self.exact,
        }
        if self.page is not None:
            d["page"] = self.page
        if self.char is not None:
            d["char"] = list(self.char)
        if self.block_id is not None:
            d["block_id"] = self.block_id
        if self.clause_key is not None:
            d["clause_key"] = self.clause_key
        if self.bbox is not None:
            d["bbox"] = list(self.bbox)
        if self.coord_space is not None:
            d["coord_space"] = self.coord_space
        return d


@dataclass
class ResolveResult:
    status: ResolveStatus
    hits: list[ResolveHit] = field(default_factory=list)
    query: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": True,
            "status": self.status,
            "count": len(self.hits),
            "hits": [h.to_dict() for h in self.hits],
            "query": dict(self.query),
        }


def _norm_ws(s: str) -> str:
    return " ".join((s or "").split())


def _find_all(haystack: str, needle: str) -> list[int]:
    if not needle:
        return []
    out: list[int] = []
    start = 0
    while True:
        i = haystack.find(needle, start)
        if i < 0:
            break
        out.append(i)
        start = i + max(1, len(needle))
    return out


def _context_ok(haystack: str, pos: int, exact: str, prefix: str, suffix: str) -> bool:
    if prefix:
        before = haystack[max(0, pos - len(prefix) - 8) : pos]
        if _norm_ws(prefix) not in _norm_ws(before) and not before.endswith(prefix):
            # Allow raw suffix match at boundary.
            if not haystack[max(0, pos - len(prefix)) : pos].endswith(prefix):
                return False
    if suffix:
        end = pos + len(exact)
        after = haystack[end : end + len(suffix) + 8]
        if _norm_ws(suffix) not in _norm_ws(after) and not after.startswith(suffix):
            if not haystack[end : end + len(suffix)].startswith(suffix):
                return False
    return True


def _hit_from_span(
    *,
    span: dict[str, Any] | None,
    exact: str,
    source: str,
    clause_key: str | None = None,
    block_id: str | None = None,
) -> ResolveHit:
    sp = span or {}
    char = sp.get("char")
    char_list = list(char) if isinstance(char, list) and len(char) == 2 else None
    bbox = sp.get("bbox")
    bbox_list = list(bbox) if isinstance(bbox, list) and len(bbox) == 4 else None
    return ResolveHit(
        page=sp.get("page") if isinstance(sp.get("page"), int) else None,
        char=char_list,
        block_id=block_id,
        clause_key=clause_key,
        bbox=bbox_list,
        coord_space=sp.get("coord_space") if isinstance(sp.get("coord_space"), str) else None,
        exact=exact,
        source=source,
    )


def resolve_anchor(
    pkg: dict[str, Any],
    *,
    exact: str,
    prefix: str = "",
    suffix: str = "",
    page: int | None = None,
    clause_key: str | None = None,
) -> ResolveResult:
    """Locate ``exact`` (+ optional context) inside package clauses/blocks/slots.

    Never silently picks among multiple matches — status becomes ``ambiguous``.
    """
    query = {
        "exact": exact,
        "prefix": prefix or None,
        "suffix": suffix or None,
        "page": page,
        "clause_key": clause_key,
    }
    needle = exact or ""
    if not needle.strip():
        return ResolveResult(status="unresolved", hits=[], query=query)

    hits: list[ResolveHit] = []

    clauses = list(pkg.get("clauses") or [])
    if clause_key:
        clauses = [
            c
            for c in clauses
            if c.get("key") == clause_key or c.get("uid") == clause_key
        ]

    for clause in clauses:
        text = str(clause.get("text") or "")
        for pos in _find_all(text, needle):
            if not _context_ok(text, pos, needle, prefix, suffix):
                continue
            spans = list(clause.get("spans") or [])
            pkg_char = package_char_for_clause_pos(clause, pos, len(needle))
            if pkg_char is not None:
                span_src = span_containing_package_char(clause, pkg_char[0]) or {}
                hit_span = {**span_src, "char": pkg_char}
            else:
                hit_span = spans[0] if spans else None
            if page is not None and hit_span and hit_span.get("page") != page:
                continue
            hits.append(
                _hit_from_span(
                    span=hit_span,
                    exact=needle,
                    source="clause",
                    clause_key=str(clause.get("key") or "") or None,
                )
            )

    if not clause_key:
        for block in pkg.get("blocks") or []:
            text = str(block.get("text") or "")
            for pos in _find_all(text, needle):
                if not _context_ok(text, pos, needle, prefix, suffix):
                    continue
                bspan: dict[str, Any] = {
                    "page": block.get("page"),
                    "char": block.get("char_span"),
                }
                if block.get("bbox") is not None:
                    bspan["bbox"] = block.get("bbox")
                if block.get("coord_space"):
                    bspan["coord_space"] = block.get("coord_space")
                elif block.get("bbox") is not None:
                    bspan["coord_space"] = "pdf_user_space"
                if isinstance(bspan.get("char"), list) and len(bspan["char"]) == 2:
                    base = int(bspan["char"][0])
                    bspan["char"] = [base + pos, base + pos + len(needle)]
                if page is not None and bspan.get("page") != page:
                    continue
                hits.append(
                    _hit_from_span(
                        span=bspan,
                        exact=needle,
                        source="block",
                        block_id=str(block.get("id") or "") or None,
                    )
                )

        for slot in pkg.get("slots") or []:
            value = str(slot.get("value") or "")
            if needle not in value:
                continue
            # Slots lack surrounding prose; skip when prefix/suffix required unless value==exact.
            if (prefix or suffix) and value != needle:
                continue
            span = dict(slot.get("span")) if isinstance(slot.get("span"), dict) else None
            if span is not None:
                idx = value.find(needle)
                cspan = span.get("char")
                if idx >= 0 and isinstance(cspan, list) and len(cspan) == 2:
                    span["char"] = [int(cspan[0]) + idx, int(cspan[0]) + idx + len(needle)]
            if page is not None and span and span.get("page") != page:
                continue
            raw_clause = str(slot.get("clause") or "") or None
            hits.append(
                _hit_from_span(
                    span=span,
                    exact=needle,
                    source="slot",
                    clause_key=raw_clause,
                    block_id=(
                        raw_clause.split(":", 1)[1]
                        if raw_clause and raw_clause.startswith("block:")
                        else None
                    ),
                )
            )

    # De-dupe by locus. Hits without package char keep their match order so
    # two occurrences in one clause are not collapsed into a silent pick.
    seen: set[tuple[Any, ...]] = set()
    unique: list[ResolveHit] = []
    for idx, h in enumerate(hits):
        char_key: tuple[Any, ...] = tuple(h.char) if h.char else ("nochar", idx)
        key = (h.source, h.clause_key, h.block_id, h.page, char_key)
        if key in seen:
            continue
        seen.add(key)
        unique.append(h)

    if not unique:
        status: ResolveStatus = "unresolved"
    elif len(unique) == 1:
        status = "exact"
    else:
        status = "ambiguous"
    return ResolveResult(status=status, hits=unique, query=query)
