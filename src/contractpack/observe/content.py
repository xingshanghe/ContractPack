"""Package content index for observe UI search / preview / LLM export."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from contractpack.clause_flags import is_title_only_parent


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


_SNIPPET_MAX = 40


def clause_index(clauses: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    """Map clause key/uid/number → clause for relation label joins."""
    index: dict[str, dict[str, Any]] = {}
    for c in clauses or []:
        if not isinstance(c, dict):
            continue
        for k in (c.get("key"), c.get("uid"), c.get("number")):
            sk = str(k or "").strip()
            if sk and sk not in index:
                index[sk] = c
    return index


def clause_label(
    clause: dict[str, Any] | None,
    key: str,
    *,
    max_snippet: int = _SNIPPET_MAX,
) -> str:
    """Human-readable endpoint label: ``number/key + title`` or text snippet."""
    key_s = str(key or "").strip()
    if not key_s:
        return ""
    if not clause:
        return key_s
    head = str(clause.get("number") or clause.get("key") or key_s).strip() or key_s
    title = str(clause.get("title") or "").strip()
    if title:
        return f"{head} {title}"
    text = " ".join(str(clause.get("text") or "").split())
    if text:
        snippet = text if len(text) <= max_snippet else text[: max_snippet - 1].rstrip() + "…"
        return f"{head} {snippet}"
    return head


def enrich_relation(
    rel: dict[str, Any],
    by_key: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Return a shallow copy of ``rel`` with from/to/resolved labels joined in."""
    out = dict(rel)
    src = str(rel.get("from") or "").strip()
    dst = rel.get("to")
    resolved = rel.get("resolved_to")
    out["from_label"] = clause_label(by_key.get(src), src) if src else ""
    if dst in (None, ""):
        out["to_label"] = ""
    else:
        dst_s = str(dst)
        out["to_label"] = clause_label(by_key.get(dst_s), dst_s)
    if resolved in (None, ""):
        out["resolved_label"] = ""
    else:
        res_s = str(resolved)
        out["resolved_label"] = clause_label(by_key.get(res_s), res_s)
    return out


def search_package(pkg: dict[str, Any], q: str, *, limit: int = 80) -> list[dict[str, Any]]:
    """Full-text-ish scan over clauses / slots / units / tables / relations."""
    q = (q or "").strip()
    if not q:
        return []
    hits: list[dict[str, Any]] = []
    by_key = clause_index(pkg.get("clauses"))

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
        enriched = enrich_relation(r, by_key)
        blob = " ".join(
            str(x or "")
            for x in (
                enriched.get("from"),
                enriched.get("to"),
                enriched.get("type"),
                enriched.get("text"),
                enriched.get("from_label"),
                enriched.get("to_label"),
                enriched.get("resolved_label"),
            )
        )
        if _hit(blob, q):
            hits.append(
                {
                    "kind": "relation",
                    "id": f"{enriched.get('from')}->{enriched.get('to')}",
                    "title": (
                        f"{enriched.get('type')}: "
                        f"{enriched.get('from_label') or enriched.get('from')} → "
                        f"{enriched.get('to_label') or enriched.get('to')}"
                    ),
                    "snippet": enriched.get("text") or "",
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

    by_key = clause_index(pkg.get("clauses")) if kind == "relations" else {}

    if q:
        qf = q.casefold()
        filtered = []
        for it in items_raw:
            probe = enrich_relation(it, by_key) if kind == "relations" else it
            blob = json.dumps(probe, ensure_ascii=False)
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
                    "parent": it.get("parent"),
                    "children": list(it.get("children") or []),
                    "level": it.get("level"),
                    "path": list(it.get("path") or []),
                    "title_only": is_title_only_parent(it),
                    "fingerprint": it.get("fingerprint"),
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
        elif kind == "relations":
            slim.append(enrich_relation(it, by_key))
        else:
            slim.append(it)

    return {"ok": True, "kind": kind, "total": total, "offset": offset, "limit": limit, "items": slim}


UNRESOLVED_NODE_ID = "__unresolved__"


def relations_as_graph(
    relations: list[dict[str, Any]] | None,
    *,
    clauses: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Project edge-list ``relations`` into ``{nodes, edges}`` for network views.

    Storage stays as a flat, readable edge list on the package. This helper is a
    read-only render projection: vertices are clause keys (plus one shared
    placeholder for dangling refs), and each relation becomes a directed edge.
    When ``clauses`` is provided, nodes/edges are annotated with human labels.
    """
    by_key = clause_index(clauses)
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    def ensure(node_id: str, *, unresolved: bool = False) -> None:
        if node_id in nodes:
            return
        if unresolved:
            nodes[node_id] = {
                "id": node_id,
                "label": "∅",
                "title": "",
                "unresolved": True,
            }
            return
        clause = by_key.get(node_id)
        nodes[node_id] = {
            "id": node_id,
            "label": clause_label(clause, node_id),
            "title": str((clause or {}).get("title") or "").strip(),
            "unresolved": False,
        }

    for idx, rel in enumerate(relations or []):
        src = str(rel.get("from") or "").strip()
        if not src:
            continue
        ensure(src)
        etype = str(rel.get("type") or "ref")
        resolved = rel.get("resolved_to")
        explicit = rel.get("to")
        target_raw = resolved if resolved not in (None, "") else explicit
        if target_raw in (None, ""):
            # Definitions annotate a clause; don't dump them onto the dangling hub.
            if etype == "def":
                target = src
                dangling = False
            else:
                ensure(UNRESOLVED_NODE_ID, unresolved=True)
                target = UNRESOLVED_NODE_ID
                dangling = True
        else:
            target = str(target_raw)
            ensure(target)
            dangling = False
        enriched = enrich_relation(rel, by_key)
        edges.append(
            {
                "id": f"e{idx}",
                "source": src,
                "target": target,
                "type": etype,
                "text": rel.get("text") or "",
                "confidence": rel.get("confidence"),
                "unresolved": dangling,
                "from": rel.get("from"),
                "to": rel.get("to"),
                "resolved_to": rel.get("resolved_to"),
                "from_label": enriched.get("from_label", ""),
                "to_label": enriched.get("to_label", ""),
                "resolved_label": enriched.get("resolved_label", ""),
            }
        )

    return {
        "ok": True,
        "nodes": list(nodes.values()),
        "edges": edges,
        "node_count": len(nodes),
        "edge_count": len(edges),
    }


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


def _safe_under(root: Path, rel: Any) -> Path | None:
    """Resolve ``rel`` under ``root``; reject absolute / escape paths."""
    from contractpack.observe.runs import resolve_under

    text = str(rel or "").strip()
    if not text or text.startswith(("/", "\\")) or ".." in Path(text).parts:
        return None
    target = resolve_under(root, text)
    if target is None or not target.is_file():
        return None
    return target


def load_model_io(out_dir: str | Path, run: dict[str, Any]) -> dict[str, Any]:
    """Resolve prompt/response text for a model-run row."""
    out = Path(out_dir)
    prompt = None
    response = None
    prompt_path = run.get("prompt_path")
    response_path = run.get("response_path")
    if prompt_path:
        p = _safe_under(out, prompt_path)
        if p is not None:
            prompt = p.read_text(encoding="utf-8")
    if response_path:
        p = _safe_under(out, response_path)
        if p is not None:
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
