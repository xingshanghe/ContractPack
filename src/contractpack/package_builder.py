"""Assemble Contract Package skeleton from S0–S2 outputs."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from contractpack.hashing import package_hash, package_id_from_hash
from contractpack.models.types import (
    PIPELINE_VERSION,
    Ledger,
    ParsedDocument,
    RunManifest,
)
from contractpack.tasks.telemetry import ModelRun, sort_model_runs


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def build_ledger(parsed: ParsedDocument) -> Ledger:
    failed = [p.no for p in parsed.pages if p.status == "failed"]
    partial = [p.no for p in parsed.pages if p.status == "partial"]
    low = sum(1 for c in parsed.clauses if c.confidence < 0.6)
    unresolved = sum(1 for e in parsed.edges if e.type == "ref" and e.resolved_to is None)
    for w in parsed.warnings:
        if w.startswith("unresolved_refs:"):
            try:
                unresolved = max(unresolved, int(w.split(":", 1)[1]))
            except ValueError:
                pass
    return Ledger(
        clauses_total=len(parsed.clauses),
        clauses_parsed=len(parsed.clauses),
        low_confidence=low,
        failed_pages=failed,
        partial_pages=partial,
        skipped_tables=0,
        unresolved_refs=unresolved,
        unresolved_set_refs=0,
        dropped_refs=0,
        blocks_total=len(parsed.blocks),
    )


def _normalize_model_runs(raw: list[Any]) -> list[dict[str, Any]]:
    runs: list[ModelRun] = []
    for item in raw:
        if isinstance(item, ModelRun):
            runs.append(item)
        elif isinstance(item, dict):
            runs.append(ModelRun(**{k: item[k] for k in ModelRun.__dataclass_fields__ if k in item}))
    return [r.to_package_dict() for r in sort_model_runs(runs)]


def build_package(
    parsed: ParsedDocument,
    *,
    finished_at: str | None = None,
    include_ids: bool = True,
) -> dict[str, Any]:
    """Build a cp/1.0 package dict.

    When ``models_enabled`` is false (0.1.0 baseline), omit optional
    ``config_hash`` / ``model_runs`` so package_hash stays equivalent.
    """
    finished = finished_at or _now_iso()
    route = parsed.route.to_dict()
    route_for_pkg = {k: v for k, v in route.items() if k != "explain"}

    ocr_pages = [
        p.no
        for p in parsed.pages
        if p.adapter == "ocr_planned" or p.reason_code in {"unsupported_format", "ocr_not_executed"}
    ]
    quality = {
        "tier": parsed.route.tier,
        "text_ratio": parsed.probe.text_ratio,
        "ocr_pages": ocr_pages,
        "warnings": list(parsed.route.expected_warnings) + list(parsed.warnings),
    }
    page_map = [p.to_dict() for p in parsed.pages]
    document = {
        "doc_id": parsed.doc_id,
        "source": parsed.source,
        "format": parsed.format,
        "doc_role": parsed.doc_role or "contract",
        "pages": len(parsed.pages),
        "quality": quality,
        "page_map": page_map,
    }

    run = RunManifest(
        run_id=parsed.run_id,
        input_sha256=parsed.input_sha256,
        pipeline=PIPELINE_VERSION,
        route=route_for_pkg,
        versions=dict(parsed.versions),
        started_at=parsed.started_at,
        finished_at=finished,
        config_hash=parsed.config_hash if parsed.models_enabled else None,
        model_runs=_normalize_model_runs(parsed.model_runs) if parsed.models_enabled else None,
    ).to_dict()

    ledger = build_ledger(parsed).to_dict()

    pkg: dict[str, Any] = {
        "package_version": "cp/1.0",
        "run": run,
        "document": document,
        "blocks": [b.to_dict() for b in parsed.blocks],
        "clauses": [c.to_dict() for c in parsed.clauses],
        "tables": [t.to_dict() for t in parsed.tables],
        "slots": [s.to_dict() for s in parsed.slots],
        "relations": [e.to_dict() for e in parsed.edges],
        "units": [u.to_dict() for u in parsed.units],
        "ledger": ledger,
    }

    if include_ids:
        ph = package_hash(pkg)
        pkg["package_hash"] = ph
        pkg["package_id"] = package_id_from_hash(ph)
    return pkg
