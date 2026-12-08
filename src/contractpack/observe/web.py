"""Local stdlib HTTP server for the observe replay UI."""

from __future__ import annotations

import json
import re
import threading
import uuid
import webbrowser
from dataclasses import dataclass, field
from email import message_from_bytes
from email.policy import default as email_policy
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from contractpack.observe.content import (
    export_llm_context,
    get_clause,
    get_unit,
    list_content,
    load_model_io,
    load_model_runs,
    load_package,
    search_package,
)
from contractpack.observe.history import RunHistoryStore, default_history_path
from contractpack.observe.spans import load_events, spans_from_events_path

STATIC_DIR = Path(__file__).resolve().parent / "static"

_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")
_ALLOWED_SUFFIXES = {".docx", ".pdf", ".doc", ".txt", ".md", ".html", ".htm", ".rtf", ".ofd", ".png", ".jpg", ".jpeg"}
MAX_PACK_BODY_BYTES = 100 * 1024 * 1024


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


def discover_profiles() -> list[str]:
    """Return sorted profile names from contractpack.<name>.toml near cwd / repo root."""
    roots = [
        Path.cwd(),
        Path(__file__).resolve().parents[2],
    ]
    names: set[str] = set()
    for root in roots:
        for path in root.glob("contractpack.*.toml"):
            # contractpack.qwen.toml → qwen
            stem = path.name
            if not stem.startswith("contractpack.") or not stem.endswith(".toml"):
                continue
            mid = stem[len("contractpack.") : -len(".toml")]
            if mid:
                names.add(mid)
    return sorted(names)


def safe_stem(filename: str) -> str:
    stem = Path(filename).stem.strip() or "upload"
    cleaned = _SAFE_STEM_RE.sub("_", stem).strip("._") or "upload"
    return cleaned[:120]


def unique_run_dir(runs_root: Path, stem: str) -> Path:
    candidate = runs_root / stem
    if not candidate.exists():
        return candidate
    n = 2
    while True:
        alt = runs_root / f"{stem}_{n}"
        if not alt.exists():
            return alt
        n += 1


@dataclass
class PackJob:
    id: str
    filename: str
    source_path: str
    out_rel: str
    status: str = "queued"  # queued | running | done | error
    error: str | None = None
    profile: str | None = None
    models_enabled: bool = False
    package_id: str | None = None
    history_id: str | None = None


@dataclass
class ObserveSession:
    """Process-local state for observe UI pack + settings."""

    out_dir: Path
    profile: str | None = None
    models_enabled: bool = False
    active_rel: str = ""
    jobs: list[PackJob] = field(default_factory=list)
    lock: threading.RLock = field(default_factory=threading.RLock)
    history: RunHistoryStore | None = None
    _worker_started: bool = False
    _wake: threading.Event = field(default_factory=threading.Event)
    _run_to_dir: Callable[..., Any] | None = None

    def __post_init__(self) -> None:
        self.out_dir = Path(self.out_dir)
        if self.history is None:
            self.history = RunHistoryStore(default_history_path(self.out_dir))

    def effective_out(self) -> Path:
        target = resolve_under(self.out_dir, self.active_rel)
        if target is None:
            with self.lock:
                self.active_rel = ""
            return self.out_dir.resolve()
        return target

    def settings_payload(self) -> dict[str, Any]:
        with self.lock:
            jobs = [self._job_dict(j) for j in self.jobs]
            queued = sum(1 for j in self.jobs if j.status == "queued")
            running = sum(1 for j in self.jobs if j.status == "running")
            return {
                "ok": True,
                "profiles": [""] + discover_profiles(),
                "profile": self.profile or "",
                "models_enabled": self.models_enabled,
                "active_run": self.active_rel,
                "out": str(self.out_dir.resolve()),
                "jobs": jobs,
                "job_summary": {
                    "total": len(self.jobs),
                    "queued": queued,
                    "running": running,
                    "done": sum(1 for j in self.jobs if j.status == "done"),
                    "error": sum(1 for j in self.jobs if j.status == "error"),
                },
                "history_db": str(self.history.path) if self.history else None,
                "history_count": self.history.count() if self.history else 0,
            }

    @staticmethod
    def _job_dict(job: PackJob) -> dict[str, Any]:
        return {
            "id": job.id,
            "filename": job.filename,
            "source_path": job.source_path,
            "out_rel": job.out_rel,
            "status": job.status,
            "error": job.error,
            "profile": job.profile or "",
            "models_enabled": job.models_enabled,
            "package_id": job.package_id,
            "history_id": job.history_id,
        }

    def update_settings(self, *, profile: Any = None, models_enabled: Any = None) -> dict[str, Any]:
        with self.lock:
            if profile is not None:
                prof = str(profile).strip()
                if prof == "":
                    self.profile = None
                else:
                    known = discover_profiles()
                    if prof not in known:
                        return {"ok": False, "error": f"unknown profile: {prof}"}
                    self.profile = prof
            if models_enabled is not None:
                self.models_enabled = bool(models_enabled)
            return self.settings_payload()

    def list_runs(self) -> dict[str, Any]:
        runs: list[dict[str, Any]] = []
        root_pkg = self.out_dir / "contract-package.json"
        if root_pkg.is_file():
            runs.append(self._run_entry("", self.out_dir))
        runs_root = self.out_dir / "runs"
        if runs_root.is_dir():
            for child in sorted(runs_root.iterdir()):
                if child.is_dir() and (child / "contract-package.json").is_file():
                    runs.append(self._run_entry(f"runs/{child.name}", child))
                elif child.is_dir():
                    # Include in-progress / failed dirs that at least exist.
                    runs.append(
                        {
                            "rel": f"runs/{child.name}",
                            "label": child.name,
                            "package_exist": False,
                            "source": None,
                            "package_id": None,
                        }
                    )
        with self.lock:
            active = self.active_rel
        return {"ok": True, "active_run": active, "runs": runs}

    def _run_entry(self, rel: str, path: Path) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "rel": rel,
            "label": path.name if rel else "(root)",
            "package_exist": True,
            "source": None,
            "package_id": None,
        }
        try:
            pkg = json.loads((path / "contract-package.json").read_text(encoding="utf-8"))
            entry["package_id"] = pkg.get("package_id")
            entry["source"] = (pkg.get("document") or {}).get("source")
        except (OSError, json.JSONDecodeError):
            entry["package_exist"] = False
        return entry

    def set_active_run(self, rel: str | None) -> dict[str, Any]:
        raw = (rel or "").strip().lstrip("/\\")
        if raw in {"", ".", "(root)"}:
            raw = ""
        if raw:
            target = resolve_under(self.out_dir, raw)
            if target is None or not target.is_dir():
                return {"ok": False, "error": f"run not found: {raw}"}
        with self.lock:
            self.active_rel = raw
        return {"ok": True, "active_run": raw, **self.list_runs()}

    def enqueue_uploads(self, files: list[tuple[str, bytes]]) -> dict[str, Any]:
        if not files:
            return {"ok": False, "error": "no files"}
        prepared: list[tuple[str, bytes]] = []
        for filename, data in files:
            name = Path(filename).name or "upload.bin"
            suffix = Path(name).suffix.lower()
            if not suffix or suffix not in _ALLOWED_SUFFIXES:
                return {
                    "ok": False,
                    "error": f"unsupported file type: {suffix or '(none)'}",
                }
            prepared.append((name, data))

        uploads = self.out_dir / "_uploads"
        uploads.mkdir(parents=True, exist_ok=True)
        runs_root = self.out_dir / "runs"
        runs_root.mkdir(parents=True, exist_ok=True)

        # Disk I/O outside the session lock; reserve run dirs under lock only.
        staged: list[tuple[str, Path, str]] = []
        with self.lock:
            for name, _data in prepared:
                stem = safe_stem(name)
                run_dir = unique_run_dir(runs_root, stem)
                run_dir.mkdir(parents=True, exist_ok=False)
                out_rel = f"runs/{run_dir.name}"
                upload_path = uploads / f"{uuid.uuid4().hex}_{name}"
                staged.append((name, upload_path, out_rel))

        for (name, data), (_n, upload_path, _out_rel) in zip(prepared, staged, strict=True):
            upload_path.write_bytes(data)

        created: list[PackJob] = []
        with self.lock:
            for name, upload_path, out_rel in staged:
                job = PackJob(
                    id=uuid.uuid4().hex[:12],
                    filename=name,
                    source_path=str(upload_path),
                    out_rel=out_rel,
                    status="queued",
                    profile=self.profile,
                    models_enabled=self.models_enabled,
                )
                self.jobs.append(job)
                created.append(job)
            self._ensure_worker()
            self._wake.set()
            first_rel = created[0].out_rel if created else self.active_rel
            if created:
                self.active_rel = created[0].out_rel
        return {
            "ok": True,
            "job_ids": [j.id for j in created],
            "jobs": [self._job_dict(j) for j in created],
            "active_run": first_rel,
        }

    def _ensure_worker(self) -> None:
        if self._worker_started:
            return
        self._worker_started = True
        thread = threading.Thread(target=self._worker_loop, name="observe-pack", daemon=True)
        thread.start()

    def _worker_loop(self) -> None:
        while True:
            self._wake.wait(timeout=1.0)
            self._wake.clear()
            while True:
                job = self._next_queued()
                if job is None:
                    break
                self._run_job(job)

    def _next_queued(self) -> PackJob | None:
        with self.lock:
            for job in self.jobs:
                if job.status == "queued":
                    job.status = "running"
                    return job
        return None

    def _run_job(self, job: PackJob) -> None:
        from contractpack.engine import run_to_dir

        runner = self._run_to_dir or run_to_dir
        out_path = self.out_dir / job.out_rel
        out_path.mkdir(parents=True, exist_ok=True)
        # Snapshot was taken at enqueue time — do not re-read session settings here.
        sets = ["parse.models=true"] if job.models_enabled else None
        no_model = not job.models_enabled
        history = self.history
        history_id = None
        if history is not None:
            history_id = history.start(
                source_name=job.filename,
                source_path=job.source_path,
                out_root=self.out_dir,
                out_rel=job.out_rel,
                profile=job.profile,
                models_enabled=job.models_enabled,
                history_id=job.id,
            )
            with self.lock:
                job.history_id = history_id
        try:
            kwargs: dict[str, Any] = {
                "units": True,
                "profile": job.profile,
                "sets": sets,
                "no_model": no_model,
            }
            # Avoid double-write when using real run_to_dir.
            if runner is run_to_dir:
                kwargs["record_history"] = False
            pkg = runner(job.source_path, out_path, **kwargs)
            package_id = None
            run_id = None
            pages = clauses = slots = units = model_runs = None
            if isinstance(pkg, dict):
                package_id = pkg.get("package_id")
                run = pkg.get("run") or {}
                doc = pkg.get("document") or {}
                run_id = run.get("run_id")
                pages = doc.get("pages")
                clauses = len(pkg.get("clauses") or [])
                slots = len(pkg.get("slots") or [])
                units = len(pkg.get("units") or [])
                model_runs = len(run.get("model_runs") or [])
            with self.lock:
                job.status = "done"
                job.package_id = package_id
                job.error = None
            if history is not None and history_id is not None:
                history.finish(
                    history_id,
                    status="done",
                    package_id=package_id,
                    run_id=run_id,
                    pages=pages,
                    clauses=clauses,
                    slots=slots,
                    units=units,
                    model_runs=model_runs,
                )
        except Exception as exc:  # noqa: BLE001 — surface to UI
            with self.lock:
                job.status = "error"
                job.error = str(exc)
            if history is not None and history_id is not None:
                history.finish(history_id, status="error", error=str(exc))


DASHBOARD_HTML = STATIC_DIR / "dashboard.html"


class ObserveHandler(SimpleHTTPRequestHandler):
    """Serves dashboard.html + JSON APIs over a run output directory."""

    session: ObserveSession

    def __init__(self, *args: Any, session: ObserveSession, **kwargs: Any) -> None:
        self.session = session
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    @property
    def out_dir(self) -> Path:
        """Effective (active) run directory for read APIs."""
        return self.session.effective_out()

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path in {"/", "/index.html", "/dashboard.html", "/replay.html"}:
            self._send_file(DASHBOARD_HTML, "text/html; charset=utf-8")
            return
        if path == "/api/settings":
            self._send_json(self.session.settings_payload())
            return
        if path == "/api/jobs":
            payload = self.session.settings_payload()
            self._send_json(
                {
                    "ok": True,
                    "jobs": payload["jobs"],
                    "job_summary": payload["job_summary"],
                }
            )
            return
        if path == "/api/runs":
            self._send_json(self.session.list_runs())
            return
        if path == "/api/history":
            try:
                limit = min(500, int((qs.get("limit") or ["50"])[0]))
                offset = max(0, int((qs.get("offset") or ["0"])[0]))
            except ValueError:
                self._send_json({"ok": False, "error": "invalid limit/offset"}, status=400)
                return
            hist = self.session.history
            if hist is None:
                self._send_json({"ok": True, "items": [], "count": 0, "total": 0})
                return
            items = [r.to_dict() for r in hist.list(limit=limit, offset=offset)]
            self._send_json(
                {
                    "ok": True,
                    "items": items,
                    "count": len(items),
                    "total": hist.count(),
                    "db": str(hist.path),
                }
            )
            return
        if path == "/api/run":
            self._send_json(self._run_summary())
            return
        if path == "/api/events":
            events = load_events(self.out_dir / "trace" / "events.jsonl")
            self._send_json({"events": events, "count": len(events)})
            return
        if path == "/api/spans":
            payload = spans_from_events_path(self.out_dir / "trace" / "events.jsonl")
            payload["out"] = str(self.out_dir)
            payload["active_run"] = self.session.active_rel
            self._send_json(payload)
            return
        if path == "/api/package":
            self._send_json(self._package_summary())
            return
        if path == "/api/search":
            q = (qs.get("q") or [""])[0]
            pkg = load_package(self.out_dir)
            if not pkg:
                self._send_json({"ok": False, "error": "no package", "hits": []})
                return
            hits = search_package(pkg, q)
            self._send_json({"ok": True, "q": q, "hits": hits, "count": len(hits)})
            return
        if path == "/api/fields":
            from contractpack.fields import build_field_index, query_fields

            pkg = load_package(self.out_dir)
            if not pkg:
                self._send_json({"ok": False, "error": "no package", "hits": []})
                return
            field = (qs.get("field") or [None])[0]
            q = (qs.get("q") or [None])[0]
            if field or q:
                try:
                    limit = min(500, int((qs.get("limit") or ["100"])[0]))
                except ValueError:
                    self._send_json({"ok": False, "error": "invalid limit"}, status=400)
                    return
                hits = query_fields(pkg, field=field, q=q, limit=limit)
                self._send_json(
                    {
                        "ok": True,
                        "field": field,
                        "q": q,
                        "hits": hits,
                        "count": len(hits),
                    }
                )
                return
            self._send_json(build_field_index(pkg))
            return
        if path == "/api/content":
            kind = (qs.get("kind") or ["clauses"])[0]
            try:
                offset = int((qs.get("offset") or ["0"])[0])
                limit = min(200, int((qs.get("limit") or ["40"])[0]))
            except ValueError:
                self._send_json({"ok": False, "error": "invalid offset/limit"}, status=400)
                return
            q = (qs.get("q") or [None])[0]
            pkg = load_package(self.out_dir)
            if not pkg:
                self._send_json({"ok": False, "error": "no package"})
                return
            self._send_json(list_content(pkg, kind, offset=offset, limit=limit, q=q))
            return
        if path == "/api/clause":
            key = (qs.get("key") or [""])[0]
            pkg = load_package(self.out_dir)
            clause = get_clause(pkg, key) if pkg else None
            if not clause:
                self._send_json({"ok": False, "error": "clause not found"})
                return
            self._send_json({"ok": True, "clause": clause})
            return
        if path == "/api/unit":
            uid = (qs.get("id") or [""])[0]
            pkg = load_package(self.out_dir)
            unit = get_unit(pkg, uid) if pkg else None
            if not unit:
                self._send_json({"ok": False, "error": "unit not found"})
                return
            self._send_json({"ok": True, "unit": unit})
            return
        if path == "/api/models":
            runs = load_model_runs(self.out_dir)
            annotated = []
            for r in runs:
                row = dict(r)
                pp = r.get("prompt_path")
                rp = r.get("response_path")
                has = False
                if pp and (self.out_dir / pp).is_file():
                    has = True
                if rp and (self.out_dir / rp).is_file():
                    has = True
                if not has and r.get("prompt_hash"):
                    legacy = (
                        self.out_dir
                        / "trace"
                        / "prompts"
                        / f"{str(r['prompt_hash']).replace(':', '_')}.txt"
                    )
                    has = legacy.is_file()
                row["has_io"] = has
                annotated.append(row)
            self._send_json({"ok": True, "runs": annotated, "count": len(annotated)})
            return
        if path == "/api/model-io":
            unit_id = (qs.get("unit_id") or [""])[0]
            task = (qs.get("task") or [""])[0]
            attempt = (qs.get("attempt") or [""])[0]
            runs = load_model_runs(self.out_dir)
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
                self._send_json({"ok": False, "error": "model run not found", "has_io": False})
                return
            self._send_json(load_model_io(self.out_dir, match))
            return
        if path == "/api/export/llm":
            pkg = load_package(self.out_dir)
            if not pkg:
                self._send_json({"ok": False, "error": "no package"})
                return
            keys = [k for k in ((qs.get("keys") or [""])[0]).split(",") if k]
            units = [u for u in ((qs.get("units") or [""])[0]).split(",") if u]
            self._send_json(
                export_llm_context(
                    pkg,
                    keys=keys or None,
                    unit_ids=units or None,
                )
            )
            return
        if path.startswith("/static/"):
            rel = path[len("/static/") :]
            target = (STATIC_DIR / rel).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())):
                self.send_error(403)
                return
            self._send_file(target)
            return
        return super().do_GET()

    def do_PUT(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/settings":
            body = self._read_json_body()
            if body is None:
                return
            result = self.session.update_settings(
                profile=body["profile"] if "profile" in body else None,
                models_enabled=body["models_enabled"] if "models_enabled" in body else None,
            )
            status = 200 if result.get("ok", True) else 400
            self._send_json(result, status=status)
            return
        self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/active-run":
            body = self._read_json_body()
            if body is None:
                return
            result = self.session.set_active_run(body.get("rel"))
            status = 200 if result.get("ok") else 400
            self._send_json(result, status=status)
            return
        if path == "/api/pack":
            files = self._read_multipart_files()
            if files is None:
                return
            result = self.session.enqueue_uploads(files)
            status = 200 if result.get("ok") else 400
            self._send_json(result, status=status)
            return
        self.send_error(404)

    def _read_json_body(self) -> dict[str, Any] | None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._send_json({"ok": False, "error": "invalid JSON"}, status=400)
            return None
        if not isinstance(data, dict):
            self._send_json({"ok": False, "error": "JSON object required"}, status=400)
            return None
        return data

    def _read_multipart_files(self) -> list[tuple[str, bytes]] | None:
        content_type = self.headers.get("Content-Type") or ""
        length = int(self.headers.get("Content-Length") or 0)
        if "multipart/form-data" not in content_type:
            self._send_json({"ok": False, "error": "multipart/form-data required"}, status=400)
            return None
        if length > MAX_PACK_BODY_BYTES:
            self._send_json(
                {
                    "ok": False,
                    "error": f"upload too large (max {MAX_PACK_BODY_BYTES} bytes)",
                },
                status=413,
            )
            # Drain request body to keep connection usable.
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            return None
        body = self.rfile.read(length) if length else b""
        try:
            msg = message_from_bytes(
                f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + body,
                policy=email_policy,
            )
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"multipart parse failed: {exc}"}, status=400)
            return None
        files: list[tuple[str, bytes]] = []
        if msg.is_multipart():
            for part in msg.iter_parts():
                disp = part.get("Content-Disposition", "")
                if "filename=" not in disp and part.get_filename() is None:
                    continue
                filename = part.get_filename() or "upload.bin"
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                if isinstance(payload, str):
                    payload = payload.encode("utf-8")
                files.append((filename, payload))
        if not files:
            self._send_json({"ok": False, "error": "no files in multipart body"}, status=400)
            return None
        return files

    def _run_summary(self) -> dict[str, Any]:
        out = self.out_dir
        events_path = out / "trace" / "events.jsonl"
        manifest_path = out / "run-manifest.json"
        summary: dict[str, Any] = {
            "out": str(out.resolve()),
            "root_out": str(self.session.out_dir.resolve()),
            "active_run": self.session.active_rel,
            "events_path": str(events_path),
            "events_exist": events_path.is_file(),
            "package_exist": (out / "contract-package.json").is_file(),
        }
        if manifest_path.is_file():
            try:
                summary["manifest"] = json.loads(manifest_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                summary["manifest"] = None
        spans = spans_from_events_path(events_path)
        summary["run_id"] = spans.get("run_id")
        summary["duration_ms"] = spans.get("duration_ms")
        summary["span_count"] = len(spans.get("spans") or [])
        summary["event_count"] = spans.get("event_count")
        summary["io_dir"] = {
            "prompts": (out / "trace" / "prompts").is_dir(),
            "responses": (out / "trace" / "responses").is_dir(),
        }
        return summary

    def _package_summary(self) -> dict[str, Any]:
        path = self.out_dir / "contract-package.json"
        if not path.is_file():
            return {"ok": False, "error": "contract-package.json not found", "active_run": self.session.active_rel}
        try:
            pkg = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": str(exc)}
        ledger = pkg.get("ledger") or {}
        doc = pkg.get("document") or {}
        quality = doc.get("quality") or {}
        return {
            "ok": True,
            "active_run": self.session.active_rel,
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

    def _send_json(self, payload: dict[str, Any], *, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str | None = None) -> None:
        if not path.is_file():
            self.send_error(404, f"missing {path.name}")
            return
        data = path.read_bytes()
        if content_type is None:
            if path.suffix == ".css":
                content_type = "text/css; charset=utf-8"
            elif path.suffix == ".js":
                content_type = "application/javascript; charset=utf-8"
            elif path.suffix == ".html":
                content_type = "text/html; charset=utf-8"
            else:
                content_type = "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve_observe_ui(
    out_dir: str | Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
) -> int:
    """Block and serve the observe dashboard. Returns 0 on clean shutdown."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if not STATIC_DIR.is_dir() or not DASHBOARD_HTML.is_file():
        raise FileNotFoundError(f"dashboard UI missing under {STATIC_DIR}")

    session = ObserveSession(out_dir=out.resolve())
    handler = partial(ObserveHandler, session=session)
    server = ThreadingHTTPServer((host, port), handler)
    url = f"http://{host}:{port}/dashboard.html"
    print(json.dumps({"ok": True, "url": url, "out": str(out.resolve())}, ensure_ascii=False))

    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(json.dumps({"ok": True, "stopped": True}, ensure_ascii=False))
    finally:
        server.server_close()
    return 0
