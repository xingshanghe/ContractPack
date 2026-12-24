"""Stable observe library facade — shared by CLI, HTTP, and Python callers.

Every public function returns a dict with an ``ok`` key (except thin passthroughs
that already include it). Offline ops take a run directory; session ops live on
``ObserveSession`` / HTTP.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contractpack.observe.content import (
    clause_index,
    enrich_relation,
    export_llm_context,
    get_clause,
    get_unit,
    list_content,
    load_model_io,
    load_model_runs,
    load_package,
    relations_as_graph,
    search_package,
)
from contractpack.observe.history import RunHistoryStore, default_history_path
from contractpack.observe.profiles import discover_profiles, profile_catalog
from contractpack.observe.runs import discover_runs
from contractpack.observe.settings_file import (
    load_ui_settings,
    ui_settings_payload,
    update_ui_settings,
)
from contractpack.observe.spans import load_events, spans_from_events_path


def require_package(out_dir: str | Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return ``(pkg, None)`` or ``(None, error_payload)``."""
    pkg = load_package(out_dir)
    if not pkg:
        return None, {"ok": False, "error": "no package", "hits": []}
    return pkg, None


def search(out_dir: str | Path, q: str, *, limit: int = 80) -> dict[str, Any]:
    pkg, err = require_package(out_dir)
    if err:
        err["hits"] = []
        return err
    hits = search_package(pkg, q, limit=limit)  # type: ignore[arg-type]
    return {"ok": True, "q": q, "hits": hits, "count": len(hits)}


def content(
    out_dir: str | Path,
    kind: str,
    *,
    offset: int = 0,
    limit: int = 50,
    q: str | None = None,
    as_view: str | None = None,
) -> dict[str, Any]:
    pkg, err = require_package(out_dir)
    if err:
        return {"ok": False, "error": "no package"}
    kind_l = (kind or "clauses").lower()
    view = (as_view or "").strip().lower()
    if kind_l == "relations" and view == "graph":
        rels = list(pkg.get("relations") or [])  # type: ignore[union-attr]
        clauses = list(pkg.get("clauses") or [])  # type: ignore[union-attr]
        if q:
            qf = q.casefold()
            by_key = clause_index(clauses)
            filtered = []
            for r in rels:
                probe = enrich_relation(r, by_key)
                if qf in json.dumps(probe, ensure_ascii=False).casefold():
                    filtered.append(r)
            rels = filtered
        return relations_as_graph(rels, clauses=clauses)
    return list_content(pkg, kind_l, offset=offset, limit=limit, q=q)  # type: ignore[arg-type]


def clause(out_dir: str | Path, key: str) -> dict[str, Any]:
    pkg = load_package(out_dir)
    found = get_clause(pkg, key) if pkg else None
    if not found:
        return {"ok": False, "error": "clause not found"}
    return {"ok": True, "clause": found}


def unit(out_dir: str | Path, unit_id: str) -> dict[str, Any]:
    pkg = load_package(out_dir)
    found = get_unit(pkg, unit_id) if pkg else None
    if not found:
        return {"ok": False, "error": "unit not found"}
    return {"ok": True, "unit": found}


def export_llm(
    out_dir: str | Path,
    *,
    keys: list[str] | None = None,
    unit_ids: list[str] | None = None,
    max_chars: int = 12000,
) -> dict[str, Any]:
    pkg = load_package(out_dir)
    if not pkg:
        return {"ok": False, "error": "no package"}
    return export_llm_context(pkg, keys=keys, unit_ids=unit_ids, max_chars=max_chars)


def models(out_dir: str | Path) -> dict[str, Any]:
    from contractpack.observe.runs import resolve_under

    root = Path(out_dir)

    def has_io_file(rel: Any) -> bool:
        text = str(rel or "").strip()
        if not text or text.startswith(("/", "\\")) or ".." in Path(text).parts:
            return False
        target = resolve_under(root, text)
        return target is not None and target.is_file()

    runs = load_model_runs(root)
    annotated = []
    for r in runs:
        row = dict(r)
        has = has_io_file(r.get("prompt_path")) or has_io_file(r.get("response_path"))
        if not has and r.get("prompt_hash"):
            legacy = root / "trace" / "prompts" / f"{str(r['prompt_hash']).replace(':', '_')}.txt"
            has = legacy.is_file()
        row["has_io"] = has
        annotated.append(row)
    return {"ok": True, "runs": annotated, "count": len(annotated)}


def model_io(
    out_dir: str | Path,
    *,
    unit_id: str = "",
    task: str = "",
    attempt: str = "",
) -> dict[str, Any]:
    runs = load_model_runs(out_dir)
    match = None
    for r in runs:
        if unit_id and r.get("unit_id") != unit_id:
            continue
        if task and r.get("task") != task:
            continue
        if attempt and str(r.get("attempt")) != str(attempt):
            continue
        match = r
        break
    if match is None and runs and unit_id:
        match = next((r for r in runs if r.get("unit_id") == unit_id), None)
    if match is None:
        return {"ok": False, "error": "model run not found", "has_io": False}
    return load_model_io(out_dir, match)


def events(out_dir: str | Path) -> dict[str, Any]:
    rows = load_events(Path(out_dir) / "trace" / "events.jsonl")
    return {"ok": True, "events": rows, "count": len(rows)}


def spans(out_dir: str | Path, *, active_run: str = "") -> dict[str, Any]:
    payload = spans_from_events_path(Path(out_dir) / "trace" / "events.jsonl")
    payload["ok"] = True
    payload["out"] = str(Path(out_dir))
    payload["active_run"] = active_run
    return payload


def package_summary(out_dir: str | Path, *, active_run: str = "") -> dict[str, Any]:
    path = Path(out_dir) / "contract-package.json"
    if not path.is_file():
        return {"ok": False, "error": "contract-package.json not found", "active_run": active_run}
    try:
        pkg = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"ok": False, "error": str(exc)}
    ledger = pkg.get("ledger") or {}
    doc = pkg.get("document") or {}
    quality = doc.get("quality") or {}
    return {
        "ok": True,
        "active_run": active_run,
        "package_id": pkg.get("package_id"),
        "package_hash": pkg.get("package_hash"),
        "run_id": (pkg.get("run") or {}).get("run_id"),
        "source": doc.get("source"),
        "format": doc.get("format"),
        "pages": doc.get("pages"),
        "tier": quality.get("tier"),
        "blocks": len(pkg.get("blocks") or []),
        "clauses": len(pkg.get("clauses") or []),
        "slots": len(pkg.get("slots") or []),
        "relations": len(pkg.get("relations") or []),
        "units": len(pkg.get("units") or []),
        "tables": len(pkg.get("tables") or []),
        "low_confidence": ledger.get("low_confidence"),
        "failed_pages": ledger.get("failed_pages"),
        "unresolved_refs": ledger.get("unresolved_refs"),
        "models": bool((pkg.get("run") or {}).get("model_runs") is not None),
        "model_runs": len((pkg.get("run") or {}).get("model_runs") or []),
    }


def run_summary(out_dir: str | Path, *, root_out: str | Path | None = None, active_run: str = "") -> dict[str, Any]:
    out = Path(out_dir)
    events_path = out / "trace" / "events.jsonl"
    manifest_path = out / "run-manifest.json"
    summary: dict[str, Any] = {
        "ok": True,
        "out": str(out.resolve()),
        "root_out": str(Path(root_out or out).resolve()),
        "active_run": active_run,
        "events_path": str(events_path),
        "events_exist": events_path.is_file(),
        "package_exist": (out / "contract-package.json").is_file(),
    }
    if manifest_path.is_file():
        try:
            summary["manifest"] = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            summary["manifest"] = None
    span_payload = spans_from_events_path(events_path)
    summary["run_id"] = span_payload.get("run_id")
    summary["duration_ms"] = span_payload.get("duration_ms")
    summary["span_count"] = len(span_payload.get("spans") or [])
    summary["event_count"] = span_payload.get("event_count")
    summary["io_dir"] = {
        "prompts": (out / "trace" / "prompts").is_dir(),
        "responses": (out / "trace" / "responses").is_dir(),
    }
    return summary


def locate(
    out_dir: str | Path,
    *,
    exact: str | None = None,
    prefix: str = "",
    suffix: str = "",
    page: int | None = None,
    char: list[int] | None = None,
    clause_key: str | None = None,
    slot_id: str | None = None,
    block_id: str | None = None,
) -> dict[str, Any]:
    from contractpack.anchors.locate import locate as locate_pkg

    pkg, err = require_package(out_dir)
    if err:
        return {"ok": False, "error": "no package", "hits": []}
    return locate_pkg(
        pkg,  # type: ignore[arg-type]
        exact=exact,
        prefix=prefix,
        suffix=suffix,
        page=page,
        char=char,
        clause_key=clause_key,
        slot_id=slot_id,
        block_id=block_id,
    )


def fields(
    out_dir: str | Path,
    *,
    field: str | None = None,
    q: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    from contractpack.fields import build_field_index, query_fields

    pkg = load_package(out_dir)
    if not pkg:
        return {"ok": False, "error": "no package", "hits": []}
    if field or q:
        hits = query_fields(pkg, field=field, q=q, limit=limit)
        return {"ok": True, "field": field, "q": q, "hits": hits, "count": len(hits)}
    return build_field_index(pkg)


def history_list(out_dir: str | Path, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    path = default_history_path(out_dir)
    if not path.is_file():
        return {"ok": True, "items": [], "count": 0, "total": 0, "db": str(path)}
    try:
        hist = RunHistoryStore(path)
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    items = [r.to_dict() for r in hist.list(limit=limit, offset=offset)]
    return {
        "ok": True,
        "items": items,
        "count": len(items),
        "total": hist.count(),
        "db": str(hist.path),
    }


def runs_list(out_dir: str | Path, *, active_rel: str = "") -> dict[str, Any]:
    return discover_runs(out_dir, active_rel=active_rel)


def settings_show(out_dir: str | Path) -> dict[str, Any]:
    return ui_settings_payload(out_dir)


def settings_update(
    out_dir: str | Path,
    *,
    profile: Any = None,
    models_enabled: Any = None,
    provider_urls: Any = None,
    provider_groups: Any = None,
) -> dict[str, Any]:
    return update_ui_settings(
        out_dir,
        profile=profile,
        models_enabled=models_enabled,
        provider_urls=provider_urls,
        provider_groups=provider_groups,
    )


def profiles_list() -> dict[str, Any]:
    catalog = profile_catalog()
    return {
        "ok": True,
        "profiles": discover_profiles(),
        "catalog": catalog["profiles"],
    }


# Re-export for callers that only import facade.
__all__ = [
    "clause",
    "content",
    "events",
    "export_llm",
    "fields",
    "history_list",
    "load_package",
    "locate",
    "load_ui_settings",
    "model_io",
    "models",
    "package_summary",
    "profiles_list",
    "require_package",
    "run_summary",
    "runs_list",
    "search",
    "settings_show",
    "settings_update",
    "spans",
    "unit",
]
