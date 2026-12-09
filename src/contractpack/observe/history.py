"""SQLite-backed run history for observe dashboard / local workspace."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def default_history_path(out_dir: str | Path) -> Path:
    """Prefer ``workspace/output/history.sqlite`` (or ``workspace/history.sqlite``)."""
    out = Path(out_dir).resolve()
    for p in (out, *out.parents):
        if p.name == "output":
            return p / "history.sqlite"
        if p.name == "workspace":
            return p / "history.sqlite"
    return out / "history.sqlite"


@dataclass
class HistoryRecord:
    id: str
    created_at: str
    finished_at: str | None
    status: str
    source_name: str | None
    source_path: str | None
    out_root: str
    out_rel: str
    profile: str | None
    models_enabled: bool
    package_id: str | None
    run_id: str | None
    error: str | None
    pages: int | None = None
    clauses: int | None = None
    slots: int | None = None
    units: int | None = None
    model_runs: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "status": self.status,
            "source_name": self.source_name,
            "source_path": self.source_path,
            "out_root": self.out_root,
            "out_rel": self.out_rel,
            "profile": self.profile or "",
            "models_enabled": self.models_enabled,
            "package_id": self.package_id,
            "run_id": self.run_id,
            "error": self.error,
            "pages": self.pages,
            "clauses": self.clauses,
            "slots": self.slots,
            "units": self.units,
            "model_runs": self.model_runs,
        }


class RunHistoryStore:
    """Thread-safe SQLite store for pack / run history."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS run_history (
                  id TEXT PRIMARY KEY,
                  created_at TEXT NOT NULL,
                  finished_at TEXT,
                  status TEXT NOT NULL,
                  source_name TEXT,
                  source_path TEXT,
                  out_root TEXT NOT NULL,
                  out_rel TEXT NOT NULL,
                  profile TEXT,
                  models_enabled INTEGER NOT NULL DEFAULT 0,
                  package_id TEXT,
                  run_id TEXT,
                  error TEXT,
                  pages INTEGER,
                  clauses INTEGER,
                  slots INTEGER,
                  units INTEGER,
                  model_runs INTEGER,
                  extra_json TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_run_history_created "
                "ON run_history(created_at DESC)"
            )

    def start(
        self,
        *,
        source_name: str | None,
        source_path: str | None,
        out_root: str | Path,
        out_rel: str,
        profile: str | None = None,
        models_enabled: bool = False,
        history_id: str | None = None,
    ) -> str:
        hid = history_id or uuid.uuid4().hex[:16]
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO run_history (
                  id, created_at, finished_at, status, source_name, source_path,
                  out_root, out_rel, profile, models_enabled
                ) VALUES (?, ?, NULL, 'running', ?, ?, ?, ?, ?, ?)
                """,
                (
                    hid,
                    _now_iso(),
                    source_name,
                    source_path,
                    str(Path(out_root).resolve()),
                    out_rel or "",
                    profile,
                    1 if models_enabled else 0,
                ),
            )
        return hid

    def finish(
        self,
        history_id: str,
        *,
        status: str,
        package_id: str | None = None,
        run_id: str | None = None,
        error: str | None = None,
        pages: int | None = None,
        clauses: int | None = None,
        slots: int | None = None,
        units: int | None = None,
        model_runs: int | None = None,
        models_enabled: bool | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        with self._lock, self._connect() as conn:
            if models_enabled is None:
                conn.execute(
                    """
                    UPDATE run_history SET
                      finished_at=?, status=?, package_id=?, run_id=?, error=?,
                      pages=?, clauses=?, slots=?, units=?, model_runs=?,
                      extra_json=?
                    WHERE id=?
                    """,
                    (
                        _now_iso(),
                        status,
                        package_id,
                        run_id,
                        error,
                        pages,
                        clauses,
                        slots,
                        units,
                        model_runs,
                        json.dumps(extra, ensure_ascii=False) if extra else None,
                        history_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE run_history SET
                      finished_at=?, status=?, package_id=?, run_id=?, error=?,
                      pages=?, clauses=?, slots=?, units=?, model_runs=?,
                      models_enabled=?, extra_json=?
                    WHERE id=?
                    """,
                    (
                        _now_iso(),
                        status,
                        package_id,
                        run_id,
                        error,
                        pages,
                        clauses,
                        slots,
                        units,
                        model_runs,
                        1 if models_enabled else 0,
                        json.dumps(extra, ensure_ascii=False) if extra else None,
                        history_id,
                    ),
                )

    def list(self, *, limit: int = 50, offset: int = 0) -> list[HistoryRecord]:
        limit = max(1, min(500, limit))
        offset = max(0, offset)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, created_at, finished_at, status, source_name, source_path,
                       out_root, out_rel, profile, models_enabled, package_id, run_id,
                       error, pages, clauses, slots, units, model_runs
                FROM run_history
                ORDER BY created_at DESC, rowid DESC
                LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def get(self, history_id: str) -> HistoryRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, created_at, finished_at, status, source_name, source_path,
                       out_root, out_rel, profile, models_enabled, package_id, run_id,
                       error, pages, clauses, slots, units, model_runs
                FROM run_history WHERE id=?
                """,
                (history_id,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def count(self) -> int:
        with self._lock, self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM run_history").fetchone()[0])

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> HistoryRecord:
        return HistoryRecord(
            id=row["id"],
            created_at=row["created_at"],
            finished_at=row["finished_at"],
            status=row["status"],
            source_name=row["source_name"],
            source_path=row["source_path"],
            out_root=row["out_root"],
            out_rel=row["out_rel"],
            profile=row["profile"],
            models_enabled=bool(row["models_enabled"]),
            package_id=row["package_id"],
            run_id=row["run_id"],
            error=row["error"],
            pages=row["pages"],
            clauses=row["clauses"],
            slots=row["slots"],
            units=row["units"],
            model_runs=row["model_runs"],
        )


def record_run_to_dir_result(
    store: RunHistoryStore,
    *,
    source_path: str | Path,
    out_dir: str | Path,
    profile: str | None,
    models_enabled: bool,
    pkg: dict[str, Any] | None = None,
    error: str | None = None,
) -> str:
    """Convenience for CLI ``run_to_dir``: one-shot start+finish."""
    src = Path(source_path)
    out = Path(out_dir)
    # out_rel relative to history root (output/) when possible
    hist_root = default_history_path(out).parent
    try:
        out_rel = str(out.resolve().relative_to(hist_root.resolve()))
    except ValueError:
        out_rel = out.name
    hid = store.start(
        source_name=src.name,
        source_path=str(src.resolve()),
        out_root=str(out.resolve()),
        out_rel=out_rel,
        profile=profile,
        models_enabled=models_enabled,
    )
    if error:
        store.finish(hid, status="error", error=error)
        return hid
    if not isinstance(pkg, dict):
        store.finish(hid, status="done")
        return hid
    doc = pkg.get("document") or {}
    run = pkg.get("run") or {}
    store.finish(
        hid,
        status="done",
        package_id=pkg.get("package_id"),
        run_id=run.get("run_id"),
        pages=doc.get("pages"),
        clauses=len(pkg.get("clauses") or []),
        slots=len(pkg.get("slots") or []),
        units=len(pkg.get("units") or []),
        model_runs=len(run.get("model_runs") or []),
    )
    return hid
