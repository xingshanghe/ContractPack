"""Package content index for observe UI search / preview / LLM export."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def load_package(out_dir: str | Path) -> dict[str, Any] | None:
    path = Path(out_dir) / "contract-package.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _hit(text: str, q: str) -> bool:
    return q.casefold() in text.casefold()


def search_package(pkg: dict[str, Any], q: str, *, limit: int = 80) -> list[dict[str, Any]]:
    """Full-text-ish scan over clauses / slots / units / tables / relations."""
    q = (q or "").strip()
    if not q:
        return []
    hits: list[dict[str, Any]] = []

    for c in pkg.get("clauses") or []:
        blob = " ".join(
            str(x or "")
            for x in (c.get("key"), c.get("number"), c.get("title"), c.get("text"), c.get("type"))
        )
        if _hit(blob, q):
            hits.append(
                {
                    "kind": "clause",
                    "id": c.get("key") or c.get("uid"),
                    "title": f"{c.get('number') or ''} {c.get('title') or c.get('key') or ''}".strip(),
                    "snippet": (c.get("text") or "")[:240],
                    "score": 1.0,
                }
            )
        if len(hits) >= limit:
            return hits

    for s in pkg.get("slots") or []:
        blob = " ".join(str(x or "") for x in (s.get("name"), s.get("value"), s.get("clause")))
        if _hit(blob, q):
            hits.append(
                {
                    "kind": "slot",
                    "id": s.get("id"),
                    "title": f"{s.get('name')} = {s.get('value')}",
                    "snippet": f"clause {s.get('clause')}",
                    "score": 0.9,
                }
            )
        if len(hits) >= limit:
            return hits

    for u in pkg.get("units") or []:
        blob = " ".join(
            str(x or "")
            for x in (u.get("id"), u.get("header"), " ".join(u.get("clauses") or []))
        )
        if _hit(blob, q):
            hits.append(
                {
                    "kind": "unit",
                    "id": u.get("id"),
                    "title": u.get("header") or u.get("id"),
                    "snippet": f"clauses={u.get('clauses')} closure={u.get('closure_status')}",
                    "score": 0.8,
                }
            )
        if len(hits) >= limit:
            return hits

    for t in pkg.get("tables") or []:
        rows = t.get("rows") or []
        flat = " ".join(" ".join(str(cell) for cell in row) for row in rows[:20])
        if _hit(flat, q) or _hit(str(t.get("id") or ""), q):
            hits.append(
                {
                    "kind": "table",
                    "id": t.get("id"),
                    "title": f"table {t.get('id')} p{t.get('page')}",
                    "snippet": flat[:240],
                    "score": 0.7,
                }
            )
        if len(hits) >= limit:
            return hits

    for r in pkg.get("relations") or []:
        blob = " ".join(str(x or "") for x in (r.get("from"), r.get("to"), r.get("type"), r.get("text")))
        if _hit(blob, q):
            hits.append(
                {
                    "kind": "relation",
                    "id": f"{r.get('from')}->{r.get('to')}",
                    "title": f"{r.get('type')}: {r.get('from')} → {r.get('to')}",
                    "snippet": r.get("text") or "",
                    "score": 0.6,
                }
            )
        if len(hits) >= limit:
            return hits

    return hits


def list_content(
    pkg: dict[str, Any],
    kind: str,
    *,
    offset: int = 0,
    limit: int = 50,
    q: str | None = None,
) -> dict[str, Any]:
    kind = kind.lower()
    items_raw: list[Any]
    if kind == "clauses":
        items_raw = list(pkg.get("clauses") or [])
    elif kind == "slots":
        items_raw = list(pkg.get("slots") or [])
    elif kind == "units":
        items_raw = list(pkg.get("units") or [])
    elif kind == "tables":
        items_raw = list(pkg.get("tables") or [])
    elif kind == "relations":
        items_raw = list(pkg.get("relations") or [])
    elif kind == "blocks":
        items_raw = list(pkg.get("blocks") or [])
    else:
        return {"ok": False, "error": f"unknown kind: {kind}"}

    if q:
        qf = q.casefold()
        filtered = []
        for it in items_raw:
            blob = json.dumps(it, ensure_ascii=False)
            if qf in blob.casefold():
                filtered.append(it)
        items_raw = filtered

    total = len(items_raw)
    page = items_raw[offset : offset + limit]
    # Slim projection for list view
    slim: list[dict[str, Any]] = []
    for it in page:
        if kind == "clauses":
            slim.append(
                {
                    "key": it.get("key"),
                    "uid": it.get("uid"),
                    "number": it.get("number"),
                    "title": it.get("title"),
                    "type": it.get("type"),
                    "confidence": it.get("confidence"),
                    "text": it.get("text"),
                    "spans": it.get("spans"),
                }
            )
        elif kind == "slots":
            slim.append(it)
        elif kind == "units":
            slim.append(
                {
                    "id": it.get("id"),
                    "header": it.get("header"),
                    "clauses": it.get("clauses"),
                    "tokens": it.get("tokens"),
                    "budget": it.get("budget"),
                    "closure": it.get("closure"),
                    "closure_status": it.get("closure_status"),
                    "dropped_refs": it.get("dropped_refs"),
                    "self_contained": it.get("self_contained"),
                }
            )
        elif kind == "tables":
            slim.append(
                {
                    "id": it.get("id"),
                    "page": it.get("page"),
                    "rows": it.get("rows"),
                    "confidence": it.get("confidence"),
                }
            )
        else:
            slim.append(it)

    return {"ok": True, "kind": kind, "total": total, "offset": offset, "limit": limit, "items": slim}


def get_clause(pkg: dict[str, Any], key: str) -> dict[str, Any] | None:
    for c in pkg.get("clauses") or []:
        if c.get("key") == key or c.get("uid") == key:
            return c
    return None


def get_unit(pkg: dict[str, Any], unit_id: str) -> dict[str, Any] | None:
    for u in pkg.get("units") or []:
        if u.get("id") == unit_id:
            # Expand clause texts for LLM-friendly recovery
            by_key = {c.get("key"): c for c in (pkg.get("clauses") or [])}
            texts = []
            for ck in u.get("clauses") or []:
                c = by_key.get(ck)
                if c:
                    texts.append(
                        {
                            "key": ck,
                            "text": c.get("text"),
                            "title": c.get("title"),
                            "spans": c.get("spans"),
                        }
                    )
            closure_texts = []
            for ck in u.get("closure") or []:
                c = by_key.get(ck)
                if c:
                    closure_texts.append({"key": ck, "text": c.get("text"), "title": c.get("title")})
            out = dict(u)
            out["clause_texts"] = texts
            out["closure_texts"] = closure_texts
            return out
    return None


def export_llm_context(
    pkg: dict[str, Any],
    *,
    keys: list[str] | None = None,
    unit_ids: list[str] | None = None,
    max_chars: int = 12000,
) -> dict[str, Any]:
    """Build a compact markdown+json payload for downstream LLM agents."""
    parts: list[str] = []
    doc = pkg.get("document") or {}
    parts.append(f"# Contract context\n")
    parts.append(f"- package_id: {pkg.get('package_id')}")
    parts.append(f"- source: {doc.get('source')}")
    parts.append(f"- tier: {(doc.get('quality') or {}).get('tier')}")
    parts.append("")

    used = 0
    selected_clauses: list[dict[str, Any]] = []
    if unit_ids:
        for uid in unit_ids:
            u = get_unit(pkg, uid)
            if not u:
                continue
            block = f"## Unit {u.get('id')}\n{u.get('header')}\n"
            for ct in u.get("clause_texts") or []:
                block += f"\n### {ct.get('key')}\n{ct.get('text')}\n"
            for ct in u.get("closure_texts") or []:
                block += f"\n### closure {ct.get('key')}\n{ct.get('text')}\n"
            if used + len(block) > max_chars:
                break
            parts.append(block)
            used += len(block)
            selected_clauses.extend(u.get("clause_texts") or [])
    elif keys:
        for key in keys:
            c = get_clause(pkg, key)
            if not c:
                continue
            block = f"## {c.get('number') or c.get('key')} {c.get('title') or ''}\n{c.get('text')}\n"
            if used + len(block) > max_chars:
                break
            parts.append(block)
            used += len(block)
            selected_clauses.append(c)
    else:
        # Default: first N clauses
        for c in (pkg.get("clauses") or [])[:30]:
            block = f"## {c.get('number') or c.get('key')} {c.get('title') or ''}\n{c.get('text')}\n"
            if used + len(block) > max_chars:
                break
            parts.append(block)
            used += len(block)
            selected_clauses.append(c)

    md = "\n".join(parts)
    return {
        "ok": True,
        "format": "markdown",
        "chars": len(md),
        "markdown": md,
        "clause_keys": [c.get("key") for c in selected_clauses if c.get("key")],
    }


_SAFE = re.compile(r"[^a-zA-Z0-9._-]+")


def safe_io_stem(task: str, unit_id: str, attempt: int) -> str:
    raw = f"{task}__{unit_id}__a{attempt}"
    return _SAFE.sub("_", raw)[:180]


def load_model_runs(out_dir: str | Path) -> list[dict[str, Any]]:
    path = Path(out_dir) / "trace" / "model-runs.jsonl"
    if not path.is_file():
        # Fall back to package embedded runs (no I/O paths).
        pkg = load_package(out_dir)
        if not pkg:
            return []
        return list((pkg.get("run") or {}).get("model_runs") or [])
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def load_model_io(out_dir: str | Path, run: dict[str, Any]) -> dict[str, Any]:
    """Resolve prompt/response text for a model-run row."""
    out = Path(out_dir)
    prompt = None
    response = None
    prompt_path = run.get("prompt_path")
    response_path = run.get("response_path")
    if prompt_path:
        p = out / prompt_path
        if p.is_file():
            prompt = p.read_text(encoding="utf-8")
    if response_path:
        p = out / response_path
        if p.is_file():
            response = p.read_text(encoding="utf-8")
    # Legacy fallback by prompt_hash filename
    if prompt is None and run.get("prompt_hash"):
        legacy = out / "trace" / "prompts" / f"{str(run['prompt_hash']).replace(':', '_')}.txt"
        if legacy.is_file():
            prompt = legacy.read_text(encoding="utf-8")
            prompt_path = str(legacy.relative_to(out))
    return {
        "ok": True,
        "run": {k: v for k, v in run.items() if k not in {"prompt", "response"}},
        "prompt": prompt,
        "response": response,
        "prompt_path": prompt_path,
        "response_path": response_path,
        "has_io": prompt is not None or response is not None,
    }
