"""Package lookups used by the locate API."""

from __future__ import annotations

from typing import Any


def find_clause(pkg: dict[str, Any], key: str) -> dict[str, Any] | None:
    for clause in pkg.get("clauses") or []:
        if clause.get("key") == key or clause.get("uid") == key:
            return clause
    return None


def find_block(pkg: dict[str, Any], block_id: str) -> dict[str, Any] | None:
    for block in pkg.get("blocks") or []:
        if block.get("id") == block_id:
            return block
    return None


def find_slot_by_hit(pkg: dict[str, Any], hit: dict[str, Any], exact: str) -> dict[str, Any] | None:
    if hit.get("slot_id"):
        for slot in pkg.get("slots") or []:
            if str(slot.get("id") or "") == str(hit.get("slot_id")):
                return slot
    clause_key = hit.get("clause_key")
    hit_char = hit.get("char")
    for slot in pkg.get("slots") or []:
        value = str(slot.get("value") or "")
        if exact and exact not in value:
            continue
        span = slot.get("span") if isinstance(slot.get("span"), dict) else {}
        if hit.get("page") and span.get("page") not in {None, hit.get("page")}:
            continue
        slot_clause = str(slot.get("clause") or "")
        block_ref = slot_clause.split(":", 1)[1] if slot_clause.startswith("block:") else None
        same_clause = not clause_key or slot_clause in {clause_key, f"block:{hit.get('block_id')}"}
        same_block = bool(block_ref) and block_ref == hit.get("block_id")
        overlap = False
        schar = span.get("char")
        if (
            isinstance(hit_char, list)
            and isinstance(schar, list)
            and len(hit_char) == 2
            and len(schar) == 2
        ):
            overlap = int(hit_char[0]) < int(schar[1]) and int(schar[0]) < int(hit_char[1])
        if same_clause or same_block or overlap:
            return slot
    return None


def block_id_for_span(pkg: dict[str, Any], span: dict[str, Any]) -> str | None:
    char = span.get("char")
    page = span.get("page")
    if not (isinstance(char, list) and len(char) == 2):
        return None
    for block in pkg.get("blocks") or []:
        if page is not None and block.get("page") != page:
            continue
        bspan = block.get("char_span")
        if isinstance(bspan, list) and len(bspan) == 2:
            if int(char[0]) < int(bspan[1]) and int(bspan[0]) < int(char[1]):
                return str(block.get("id") or "") or None
        elif str(block.get("text") or "") and str(block.get("text")) in str(span.get("text") or ""):
            return str(block.get("id") or "") or None
    for block in pkg.get("blocks") or []:
        if page is not None and block.get("page") != page:
            continue
        bspan = block.get("char_span")
        if isinstance(bspan, list) and len(bspan) == 2:
            if int(bspan[0]) <= int(char[0]) and int(char[1]) <= int(bspan[1]):
                return str(block.get("id") or "") or None
    return None


def clause_key_for_block(pkg: dict[str, Any], block: dict[str, Any]) -> str | None:
    bspan = block.get("char_span")
    page = block.get("page")
    text = str(block.get("text") or "")
    for clause in pkg.get("clauses") or []:
        ctext = str(clause.get("text") or "")
        if text and text in ctext:
            return str(clause.get("key") or "") or None
        for span in clause.get("spans") or []:
            if page is not None and span.get("page") != page:
                continue
            cspan = span.get("char")
            if (
                isinstance(bspan, list)
                and isinstance(cspan, list)
                and len(bspan) == 2
                and len(cspan) == 2
                and int(cspan[0]) < int(bspan[1])
                and int(bspan[0]) < int(cspan[1])
            ):
                return str(clause.get("key") or "") or None
    return None


def slot_haystack(pkg: dict[str, Any], slot: dict[str, Any], value: str) -> tuple[str, int]:
    clause_key = slot.get("clause")
    if isinstance(clause_key, str) and clause_key.startswith("block:"):
        block = find_block(pkg, clause_key.split(":", 1)[1])
        text = str((block or {}).get("text") or value)
    else:
        clause = find_clause(pkg, str(clause_key or ""))
        text = str((clause or {}).get("text") or value)
    idx = text.find(value) if value else -1
    if idx < 0:
        return text or value, 0
    return text, idx
