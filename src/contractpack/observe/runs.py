"""Discover pack run directories under a fixed output root."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from contractpack.observe.history import RunHistoryStore, default_history_path

_DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PRIVATE_DIR_PREFIXES = ("_", ".")


def resolve_under(root: Path, rel: str) -> Path | None:
    """Resolve ``rel`` under ``root``; return None on escape or empty invalid path."""
    cleaned = (rel or "").strip().lstrip("/\\")
    if not cleaned:
        return root.resolve()
    base = root.resolve()
    target = (base / cleaned).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    return target


def guess_source_name(rel: str) -> str | None:
    """Best-effort display name from ``YYYY-MM-DD/<stem>/<id>`` or legacy ``runs/<stem>``."""
    parts = [p for p in (rel or "").split("/") if p]
    if len(parts) >= 3 and _DATE_DIR_RE.match(parts[0]):
        return parts[1]
    if len(parts) >= 2 and parts[0] == "runs":
        return parts[-1]
    if len(parts) >= 3 and parts[0] == "dashboard" and parts[1] == "runs":
        return parts[-1]
    return parts[-1] if parts else None


def path_mtime_iso(path: Path) -> str | None:
    try:
        return (
            datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
            .astimezone()
            .isoformat(timespec="seconds")
        )
    except OSError:
        return None


def apply_run_labels(entry: dict[str, Any], *, rel: str, path: Path) -> dict[str, Any]:
    source_name = entry.get("source_name")
    if not source_name and entry.get("source"):
        source_name = Path(str(entry["source"])).name or None
    if not source_name:
        source_name = guess_source_name(rel)
    created_at = entry.get("created_at") or path_mtime_iso(path)
    entry["source_name"] = source_name
    entry["created_at"] = created_at
    if rel:
        entry["label"] = source_name or rel
    else:
        entry["label"] = "(root)"
    return entry


def run_stub(rel: str, path: Path) -> dict[str, Any]:
    return apply_run_labels(
        {
            "rel": rel,
            "label": rel,
            "package_exist": False,
            "source": None,
            "source_name": None,
            "created_at": None,
            "package_id": None,
        },
        rel=rel,
        path=path,
    )


def run_entry(rel: str, path: Path) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "rel": rel,
        "label": rel if rel else "(root)",
        "package_exist": True,
        "source": None,
        "source_name": None,
        "created_at": None,
        "package_id": None,
    }
    try:
        pkg = json.loads((path / "contract-package.json").read_text(encoding="utf-8"))
        entry["package_id"] = pkg.get("package_id")
        entry["source"] = (pkg.get("document") or {}).get("source")
        run = pkg.get("run") or {}
        started = run.get("started_at") or run.get("finished_at")
        if isinstance(started, str) and started.strip():
            entry["created_at"] = started.strip()
    except (OSError, json.JSONDecodeError):
        entry["package_exist"] = False
    return apply_run_labels(entry, rel=rel, path=path)


def run_rel_aliases(rel: str) -> list[str]:
    """``runs/...`` ↔ ``dashboard/runs/...`` aliases used by history and discovery."""
    cleaned = (rel or "").strip().lstrip("/\\")
    if not cleaned:
        return [""]
    aliases = [cleaned]
    if cleaned.startswith("dashboard/"):
        aliases.append(cleaned[len("dashboard/") :])
    elif cleaned.startswith("runs/"):
        aliases.append(f"dashboard/{cleaned}")
    out: list[str] = []
    seen: set[str] = set()
    for a in aliases:
        if a in seen:
            continue
        seen.add(a)
        out.append(a)
    return out


def enrich_runs_from_history(runs: list[dict[str, Any]], history: RunHistoryStore | None) -> None:
    """Prefer history filename / created_at / profile when the SQLite row matches ``out_rel``."""
    if history is None or not runs:
        return
    by_rel: dict[str, Any] = {}
    try:
        for row in history.list(limit=200):
            for key in run_rel_aliases(row.out_rel or ""):
                if key and key not in by_rel:
                    by_rel[key] = row
    except (OSError, sqlite3.Error):
        return
    for entry in runs:
        rel = (entry.get("rel") or "").strip()
        row = None
        for key in run_rel_aliases(rel):
            row = by_rel.get(key)
            if row is not None:
                break
        if row is None:
            continue
        if row.source_name:
            entry["source_name"] = row.source_name
            if rel:
                entry["label"] = row.source_name
        if row.created_at:
            entry["created_at"] = row.created_at
        if row.source_path and not entry.get("source"):
            entry["source"] = row.source_path
        # Surface the engine used for this run so the dashboard can select it
        # while viewing (read-only); empty string = rules-only.
        entry["profile"] = (row.profile or "") if row.profile is not None else ""
        entry["models_enabled"] = bool(row.models_enabled)


def discover_runs(
    out_dir: str | Path,
    *,
    active_rel: str = "",
    history: RunHistoryStore | None = None,
    load_history: bool = True,
) -> dict[str, Any]:
    """List runs under ``out_dir`` (dated + legacy layouts)."""
    root = Path(out_dir)
    runs: list[dict[str, Any]] = []
    root_pkg = root / "contract-package.json"
    if root_pkg.is_file():
        runs.append(run_entry("", root))

    for day in sorted(root.iterdir() if root.is_dir() else [], key=lambda p: p.name):
        if not day.is_dir() or day.name.startswith(_PRIVATE_DIR_PREFIXES) or not _DATE_DIR_RE.match(day.name):
            continue
        for stem_dir in sorted(day.iterdir(), key=lambda p: p.name):
            if not stem_dir.is_dir() or stem_dir.name.startswith(_PRIVATE_DIR_PREFIXES):
                continue
            for job_dir in sorted(stem_dir.iterdir(), key=lambda p: p.name):
                if not job_dir.is_dir() or job_dir.name.startswith(_PRIVATE_DIR_PREFIXES):
                    continue
                rel = f"{day.name}/{stem_dir.name}/{job_dir.name}"
                if (job_dir / "contract-package.json").is_file():
                    runs.append(run_entry(rel, job_dir))
                else:
                    runs.append(run_stub(rel, job_dir))

    for legacy in ("runs", "dashboard/runs"):
        runs_root = root.joinpath(*legacy.split("/"))
        if not runs_root.is_dir():
            continue
        for child in sorted(runs_root.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name.startswith(_PRIVATE_DIR_PREFIXES):
                continue
            rel = f"{legacy}/{child.name}"
            if (child / "contract-package.json").is_file():
                runs.append(run_entry(rel, child))
            else:
                runs.append(run_stub(rel, child))

    hist = history
    if hist is None and load_history:
        hist_path = default_history_path(root)
        if hist_path.is_file():
            try:
                hist = RunHistoryStore(hist_path)
            except (OSError, sqlite3.Error):
                hist = None
    enrich_runs_from_history(runs, hist)
    return {"ok": True, "active_run": active_rel, "runs": runs}


def resolve_run_rel(out_dir: str | Path, rel: str) -> str | None:
    """Map a history/UI rel onto an existing directory under ``out_dir``."""
    root = Path(out_dir)
    cleaned = (rel or "").strip().lstrip("/\\")
    if cleaned in {"", ".", "(root)"}:
        return ""
    seen: set[str] = set()
    for cand in run_rel_aliases(cleaned):
        if cand in seen:
            continue
        seen.add(cand)
        target = resolve_under(root, cand)
        if target is not None and target.is_dir():
            return cand
    return None
