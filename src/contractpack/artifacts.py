"""Stage artifacts + page checkpoints for replay/trace."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contractpack.hashing import sha256_hex


def _write_json(path: Path, payload: dict[str, Any] | list[Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8")
    return "sha256:" + sha256_hex(text.encode("utf-8"))


def write_stage_artifact(out_dir: Path, stage: str, payload: dict[str, Any]) -> Path:
    path = out_dir / "trace" / "stages" / f"{stage}.json"
    digest = _write_json(path, payload)
    meta = {"stage": stage, "path": str(path.relative_to(out_dir)), "content_sha256": digest}
    _write_json(out_dir / "trace" / "stages" / f"{stage}.meta.json", meta)
    return path


def write_page_checkpoint(
    out_dir: Path,
    stage: str,
    page_no: int,
    payload: dict[str, Any],
) -> Path:
    path = out_dir / "checkpoints" / stage / f"page-{page_no:04d}.json"
    _write_json(path, payload)
    return path


def write_run_artifacts(out_dir: Path, pkg: dict[str, Any]) -> dict[str, str]:
    """Persist stage snapshots derived from a finished package."""
    written: dict[str, str] = {}
    stages = {
        "S2": {
            "blocks": pkg.get("blocks") or [],
            "page_map": (pkg.get("document") or {}).get("page_map") or [],
        },
        "S3": {"clauses": pkg.get("clauses") or [], "tables": pkg.get("tables") or []},
        "S4": {"slots": pkg.get("slots") or []},
        "S5": {"relations": pkg.get("relations") or []},
        "S6": {"units": pkg.get("units") or []},
    }
    for stage, payload in stages.items():
        path = write_stage_artifact(out_dir, stage, payload)
        written[stage] = str(path)

    # Page checkpoints from page_map (S2 completion markers).
    for entry in (pkg.get("document") or {}).get("page_map") or []:
        page_no = int(entry.get("page") or 0)
        if page_no <= 0:
            continue
        write_page_checkpoint(
            out_dir,
            "S2",
            page_no,
            {
                "page": entry,
                "page_id": entry.get("page_id"),
                "status": entry.get("status"),
            },
        )
    return written


def load_package(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "contract-package.json"
    if not path.is_file():
        raise FileNotFoundError(f"missing package: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_stage_artifact(run_dir: Path, stage: str) -> dict[str, Any] | None:
    path = run_dir / "trace" / "stages" / f"{stage}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def package_diff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Coarse package-level diff for replay rerun mode."""

    def _conf_hist(clauses: list[dict[str, Any]]) -> dict[str, int]:
        buckets = {"lt_0.6": 0, "0.6_0.9": 0, "ge_0.9": 0}
        for c in clauses:
            conf = float(c.get("confidence") or 0.0)
            if conf < 0.6:
                buckets["lt_0.6"] += 1
            elif conf < 0.9:
                buckets["0.6_0.9"] += 1
            else:
                buckets["ge_0.9"] += 1
        return buckets

    return {
        "clauses": {
            "a": len(a.get("clauses") or []),
            "b": len(b.get("clauses") or []),
        },
        "pages": {
            "a": (a.get("document") or {}).get("pages"),
            "b": (b.get("document") or {}).get("pages"),
        },
        "doc_role": {
            "a": (a.get("document") or {}).get("doc_role"),
            "b": (b.get("document") or {}).get("doc_role"),
            "equal": (a.get("document") or {}).get("doc_role")
            == (b.get("document") or {}).get("doc_role"),
        },
        "slots": {
            "a": len(a.get("slots") or []),
            "b": len(b.get("slots") or []),
        },
        "relations": {
            "a": len(a.get("relations") or []),
            "b": len(b.get("relations") or []),
        },
        "units": {
            "a": len(a.get("units") or []),
            "b": len(b.get("units") or []),
        },
        "confidence": {
            "a": _conf_hist(a.get("clauses") or []),
            "b": _conf_hist(b.get("clauses") or []),
        },
        "package_hash": {
            "a": a.get("package_hash"),
            "b": b.get("package_hash"),
            "equal": a.get("package_hash") == b.get("package_hash"),
        },
    }
