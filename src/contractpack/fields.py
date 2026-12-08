"""Field index + query over package slots (with source locations)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# Chinese / English aliases → canonical slot field names.
# Prefer specific phrases (合同名称) over bare words (名称) to avoid mis-query.
FIELD_ALIASES: dict[str, str] = {
    "合同名称": "contract.title",
    "项目名称": "contract.title",
    "协议名称": "contract.title",
    "title": "contract.title",
    "contract.title": "contract.title",
    "合同编号": "contract.no",
    "协议编号": "contract.no",
    "文号": "contract.no",
    "contract.no": "contract.no",
    "合同类型": "contract.type",
    "协议类型": "contract.type",
    "认证类型": "contract.type",
    "contract.type": "contract.type",
    "单位": "org",
    "单位名称": "org",
    "委托单位": "org",
    "申请组织": "org",
    "获证组织": "org",
    "认证机构": "org",
    "org": "org",
    "承办人": "handler",
    "经办人": "handler",
    "联系人": "handler",
    "项目负责人": "handler",
    "handler": "handler",
    "签订日期": "date",
    "date": "date",
    "当事人": "party",
    "甲方": "party",
    "乙方": "party",
    "party": "party",
    "信用代码": "party.uscc",
    "统一社会信用代码": "party.uscc",
    "party.uscc": "party.uscc",
    "金额": "amount",
    "amount": "amount",
    "付款比例": "payment.ratio",
    "payment.ratio": "payment.ratio",
}


def canonical_field(name: str) -> str:
    key = (name or "").strip()
    return FIELD_ALIASES.get(key, FIELD_ALIASES.get(key.casefold(), key))


def _slot_location(pkg: dict[str, Any], slot: dict[str, Any]) -> dict[str, Any]:
    doc = pkg.get("document") or {}
    span = slot.get("span") or {}
    clause_key = slot.get("clause")
    loc: dict[str, Any] = {
        "source": doc.get("source"),
        "doc_id": doc.get("doc_id"),
        "clause": clause_key,
        "page": span.get("page"),
        "char": span.get("char"),
        "span": span if span else None,
    }
    # Enrich with clause/block text anchor when available.
    if isinstance(clause_key, str) and clause_key.startswith("block:"):
        bid = clause_key.split(":", 1)[1]
        for b in pkg.get("blocks") or []:
            if b.get("id") == bid:
                loc["block_id"] = bid
                loc["anchor_text"] = (b.get("text") or "")[:200]
                if b.get("bbox") is not None:
                    loc["bbox"] = b.get("bbox")
                break
    else:
        for c in pkg.get("clauses") or []:
            if c.get("key") == clause_key:
                loc["anchor_text"] = (c.get("text") or "")[:200]
                loc["clause_spans"] = c.get("spans")
                break
    return loc


def build_field_index(pkg: dict[str, Any]) -> dict[str, Any]:
    fields: dict[str, list[dict[str, Any]]] = {}
    for slot in pkg.get("slots") or []:
        name = str(slot.get("name") or "")
        if not name:
            continue
        entry = {
            "id": slot.get("id"),
            "field": name,
            "value": slot.get("value"),
            "normalized": slot.get("normalized"),
            "confidence": slot.get("confidence"),
            "source": slot.get("source"),
            "location": _slot_location(pkg, slot),
        }
        fields.setdefault(name, []).append(entry)
    return {
        "ok": True,
        "package_id": pkg.get("package_id"),
        "doc_id": (pkg.get("document") or {}).get("doc_id"),
        "source": (pkg.get("document") or {}).get("source"),
        "field_names": sorted(fields.keys()),
        "fields": fields,
        "aliases": dict(FIELD_ALIASES),
    }


def query_fields(
    pkg: dict[str, Any],
    *,
    field: str | None = None,
    q: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Query slots by canonical/alias field name and optional value substring."""
    want = canonical_field(field) if field else None
    needle = (q or "").strip().casefold()
    hits: list[dict[str, Any]] = []
    for slot in pkg.get("slots") or []:
        name = str(slot.get("name") or "")
        if want and name != want:
            continue
        value = str(slot.get("value") or "")
        norm = slot.get("normalized")
        blob = value
        if isinstance(norm, dict):
            blob = blob + " " + " ".join(str(v) for v in norm.values() if v is not None)
        if needle and needle not in blob.casefold():
            continue
        hits.append(
            {
                "id": slot.get("id"),
                "field": name,
                "value": slot.get("value"),
                "normalized": slot.get("normalized"),
                "confidence": slot.get("confidence"),
                "source": slot.get("source"),
                "location": _slot_location(pkg, slot),
            }
        )
        if len(hits) >= limit:
            break
    return hits


def load_package(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if p.is_dir():
        p = p / "contract-package.json"
    return json.loads(p.read_text(encoding="utf-8"))
