"""Local stdlib HTTP server for the observe replay UI."""

from __future__ import annotations

import copy
import json
import os
import platform
import re
import subprocess
import threading
import uuid
import webbrowser
from dataclasses import dataclass, field
from functools import partial
from email import message_from_bytes
from email.policy import default as email_policy
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from posixpath import normpath
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from contractpack.observe import facade as obs_facade
from contractpack.observe.history import RunHistoryStore, default_history_path
from contractpack.observe.profiles import (
    discover_profiles,
    is_valid_provider_name,
    mask_api_key,
    parse_ui_provider_model,
    profile_alias_rows,
    profile_catalog,
    provider_urls_from_groups,
    providers_view,
    resolve_runtime_profile,
)
from contractpack.observe.run_layout import make_run_out_rel, safe_stem
from contractpack.observe.runs import (
    discover_runs,
    resolve_run_rel,
    resolve_under,
)
from contractpack.observe.settings_file import (
    build_profile_options,
    load_ui_settings,
    save_ui_settings,
    update_ui_settings,
)
from contractpack.observe.settings_store import default_settings_db_path

STATIC_DIR = Path(__file__).resolve().parent / "static"

_ALLOWED_SUFFIXES = {".docx", ".pdf", ".doc", ".txt", ".md", ".html", ".htm", ".rtf", ".ofd", ".png", ".jpg", ".jpeg"}
# OS-open is a local convenience; exclude scriptable/executable document types.
_OPEN_SUFFIXES = {".docx", ".pdf", ".doc", ".txt", ".md", ".rtf", ".ofd", ".png", ".jpg", ".jpeg"}
MAX_PACK_BODY_BYTES = 100 * 1024 * 1024


def open_with_local_app(path: Path) -> None:
    """Open a local file with the OS default application."""
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(str(target))
    system = platform.system()
    if system == "Darwin":
        subprocess.Popen(["open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif system == "Windows":
        os.startfile(str(target))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def unique_run_dir(runs_root: Path, stem: str) -> Path:
    """Legacy helper kept for callers/tests that still allocate flat ``runs/<stem>`` dirs."""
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
    provider_urls: dict[str, str] = field(default_factory=dict)
    provider_groups: list[dict[str, Any]] = field(default_factory=list)
    package_id: str | None = None
    history_id: str | None = None


def _public_provider_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """API-safe group view (no plaintext keys)."""
    out: list[dict[str, Any]] = []
    for g in groups:
        key = str(g.get("api_key") or "")
        out.append(
            {
                "id": g.get("id"),
                "use_api_key": bool(g.get("use_api_key")),
                "override_base_url": bool(g.get("override_base_url")),
                "base_url": str(g.get("base_url") or ""),
                "has_api_key": bool(key),
                "api_key_masked": mask_api_key(key),
                "models": list(g.get("models") or []),
            }
        )
    return out


def build_job_config_sets(
    groups: list[dict[str, Any]],
    *,
    catalog: dict[str, Any] | None = None,
    active_provider: str | None = None,
    active_model: str | None = None,
) -> tuple[list[str], dict[str, str]]:
    """Build ``--set`` overrides and in-memory API keys from provider groups.

    Returns ``(sets, provider_api_keys)``. Keys are passed to ``run_to_dir`` via
    ``provider_api_keys`` (never written into process ``os.environ``).
    Enabled models map onto profile aliases for the provider **by list index**.

    When ``active_provider`` is set (UI ``@provider`` / ``@provider::model``),
    all aliases are remapped onto that provider so custom BYO engines run.
    ``active_model`` pins every alias to that single model when provided.
    """
    sets: list[str] = ["parse.models=auto"]
    api_keys: dict[str, str] = {}
    cat = catalog or profile_catalog(None)
    selected = cat.get("selected") or {}
    selected_name = str(selected.get("name") or "").strip() or None
    # Full alias list from TOML (catalog.models dedupes by model name — misses mid==small).
    alias_rows = profile_alias_rows(selected_name)
    if not alias_rows:
        for prof in cat.get("profiles") or []:
            alias_rows.extend(profile_alias_rows(str(prof.get("name") or "") or None))
            if alias_rows:
                break
    # UI-catalog rows still used for non-active provider→alias matching fallback.
    catalog_alias_rows = list(selected.get("models") or [])
    if not catalog_alias_rows:
        for prof in cat.get("profiles") or []:
            catalog_alias_rows.extend(prof.get("models") or [])

    catalog_providers: set[str] = set()
    for prof in cat.get("profiles") or []:
        for prov in prof.get("providers") or []:
            name = str(prov.get("name") or "").strip()
            if name:
                catalog_providers.add(name)
    # Always treat ollama as known (seeded even without TOML).
    catalog_providers.add("ollama")

    active = (active_provider or "").strip() or None
    if active and not is_valid_provider_name(active):
        active = None

    all_aliases: list[str] = []
    seen_alias: set[str] = set()
    for row in alias_rows:
        a = str(row.get("alias") or "").strip()
        if not a or a in seen_alias:
            continue
        seen_alias.add(a)
        all_aliases.append(a)

    active_group: dict[str, Any] | None = None
    for group in groups:
        prov_id = str(group.get("id") or "").strip()
        if not is_valid_provider_name(prov_id):
            continue
        is_active = active is not None and prov_id == active
        if is_active:
            active_group = group
        url = str(group.get("base_url") or "").strip() if group.get("override_base_url") else ""
        if is_active and not url:
            url = str(group.get("base_url") or "").strip()
        if prov_id not in catalog_providers and (url or is_active):
            # Register BYO OpenAI-compatible provider so --set / api_key inject work.
            sets.append(f"models.providers.{prov_id}.type=openai_compat")
        if url:
            sets.append(f"models.providers.{prov_id}.base_url={url}")
        if group.get("use_api_key"):
            key = str(group.get("api_key") or "").strip()
            if key:
                api_keys[prov_id] = key
        # When a UI @provider is active, only that group remaps aliases (final pass).
        if active is not None:
            continue
        enabled = [
            str(m.get("name") or "").strip()
            for m in (group.get("models") or [])
            if isinstance(m, dict) and m.get("enabled", True) and str(m.get("name") or "").strip()
        ]
        if not enabled:
            continue
        match_rows = alias_rows or catalog_alias_rows
        aliases = [
            str(row.get("alias") or "").strip()
            for row in match_rows
            if str(row.get("provider") or "") == prov_id and str(row.get("alias") or "").strip()
        ]
        seen: set[str] = set()
        ordered_aliases: list[str] = []
        for a in aliases:
            if a in seen:
                continue
            seen.add(a)
            ordered_aliases.append(a)
        for idx, alias in enumerate(ordered_aliases):
            model_name = enabled[min(idx, len(enabled) - 1)]
            sets.append(f"models.aliases.{alias}.model={model_name}")
            sets.append(f"models.aliases.{alias}.model_ver={model_name}@ui")

    if active and active_group is not None and all_aliases:
        pinned = (active_model or "").strip()
        enabled = (
            [pinned]
            if pinned
            else [
                str(m.get("name") or "").strip()
                for m in (active_group.get("models") or [])
                if isinstance(m, dict)
                and m.get("enabled", True)
                and str(m.get("name") or "").strip()
            ]
        )
        if enabled:
            for idx, alias in enumerate(all_aliases):
                model_name = enabled[min(idx, len(enabled) - 1)]
                sets.append(f"models.aliases.{alias}.provider={active}")
                sets.append(f"models.aliases.{alias}.model={model_name}")
                sets.append(f"models.aliases.{alias}.model_ver={model_name}@ui")
    return sets, api_keys


@dataclass
class ObserveSession:
    """Process-local state for observe UI pack + settings."""

    out_dir: Path
    profile: str | None = None
    models_enabled: bool = False
    provider_urls: dict[str, str] = field(default_factory=dict)
    provider_groups: list[dict[str, Any]] = field(default_factory=list)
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
        self._load_persisted_settings()

    def settings_path(self) -> Path:
        from contractpack.observe.settings_file import settings_path as _settings_path

        return _settings_path(self.out_dir)

    def _load_persisted_settings(self) -> None:
        data = load_ui_settings(self.out_dir)
        prof = str(data.get("profile") or "").strip()
        self.profile = prof or None
        self.models_enabled = bool(data.get("models_enabled"))
        self.provider_groups = [dict(g) for g in (data.get("provider_groups") or [])]
        self.provider_urls = dict(data.get("provider_urls") or {}) or provider_urls_from_groups(
            self.provider_groups
        )

    def _persist_settings(self) -> None:
        save_ui_settings(
            self.out_dir,
            profile=self.profile,
            models_enabled=self.models_enabled,
            provider_urls=self.provider_urls,
            provider_groups=self.provider_groups,
        )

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
            toml_profile, _active = resolve_runtime_profile(self.profile)
            catalog = profile_catalog(toml_profile)
            providers = providers_view(
                catalog,
                provider_urls=self.provider_urls,
                provider_groups=self.provider_groups,
            )
            selected = catalog.get("selected")
            return {
                "ok": True,
                "profiles": discover_profiles() + [""],
                "profile_options": build_profile_options(
                    catalog, provider_groups=self.provider_groups
                ),
                "profile": self.profile or "",
                "models_enabled": self.models_enabled,
                "models": (selected or {}).get("models") or [],
                "providers": providers,
                "provider_urls": dict(self.provider_urls),
                "provider_groups": _public_provider_groups(self.provider_groups),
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
                "settings_db": str(default_settings_db_path(self.out_dir)),
                "history_db": str(self.history.path) if self.history else None,
                "history_count": self.history.count() if self.history else 0,
            }

    def _providers_view(self, catalog: dict[str, Any]) -> list[dict[str, Any]]:
        """Merge profile providers with session group overrides (Ollama-first)."""
        return providers_view(
            catalog,
            provider_urls=self.provider_urls,
            provider_groups=self.provider_groups,
        )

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
            "provider_urls": dict(job.provider_urls or {}),
            "provider_groups": _public_provider_groups(job.provider_groups or []),
            "package_id": job.package_id,
            "history_id": job.history_id,
        }

    def update_settings(
        self,
        *,
        profile: Any = None,
        models_enabled: Any = None,
        provider_urls: Any = None,
        provider_groups: Any = None,
    ) -> dict[str, Any]:
        with self.lock:
            result = update_ui_settings(
                self.out_dir,
                profile=profile,
                models_enabled=models_enabled,
                provider_urls=provider_urls,
                provider_groups=provider_groups,
            )
            if not result.get("ok", True):
                return result
            self._load_persisted_settings()
            return self.settings_payload()

    def list_runs(self) -> dict[str, Any]:
        with self.lock:
            active = self.active_rel
            hist = self.history
        return discover_runs(
            self.out_dir,
            active_rel=active,
            history=hist,
            load_history=False,
        )

    def _resolve_run_rel(self, rel: str) -> str | None:
        """Map a history/UI rel onto an existing directory under ``out_dir``."""
        return resolve_run_rel(self.out_dir, rel)

    def set_active_run(self, rel: str | None) -> dict[str, Any]:
        raw = (rel or "").strip().lstrip("/\\")
        if raw in {"", ".", "(root)"}:
            resolved = ""
        else:
            resolved_opt = self._resolve_run_rel(raw)
            if resolved_opt is None:
                return {"ok": False, "error": f"run not found: {raw}"}
            resolved = resolved_opt
        with self.lock:
            self.active_rel = resolved
        return {"ok": True, "active_run": resolved, **self.list_runs()}

    def open_upload(self, filename: str, data: bytes) -> dict[str, Any]:
        """Stage one browser-selected file under out_dir and open with the OS app."""
        name = Path(filename).name or "upload.bin"
        suffix = Path(name).suffix.lower()
        if not suffix or suffix not in _OPEN_SUFFIXES:
            return {"ok": False, "error": f"unsupported open type: {suffix or '(none)'}"}
        if len(data) > MAX_PACK_BODY_BYTES:
            return {"ok": False, "error": f"file too large (max {MAX_PACK_BODY_BYTES} bytes)"}
        open_root = self.out_dir / "_open"
        open_root.mkdir(parents=True, exist_ok=True)
        target = open_root / f"{uuid.uuid4().hex[:10]}_{safe_stem(name)}{suffix}"
        try:
            target.write_bytes(data)
            open_with_local_app(target)
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": str(target), "filename": name}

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

        # Disk I/O outside the session lock; reserve run dirs under lock only.
        # Layout: <out>/<YYYY-MM-DD>/<filename>/<task_id>/
        staged: list[tuple[str, Path, str, str]] = []
        try:
            with self.lock:
                for name, _data in prepared:
                    job_id = uuid.uuid4().hex[:12]
                    out_rel = make_run_out_rel(name, job_id)
                    run_dir = self.out_dir / out_rel
                    run_dir.mkdir(parents=True, exist_ok=False)
                    upload_path = uploads / f"{uuid.uuid4().hex}_{name}"
                    staged.append((name, upload_path, out_rel, job_id))
        except OSError as exc:
            return {"ok": False, "error": f"failed to stage run dir: {exc}"}

        try:
            for (name, data), (_n, upload_path, _out_rel, _job_id) in zip(prepared, staged, strict=True):
                upload_path.write_bytes(data)
        except OSError as exc:
            return {"ok": False, "error": f"failed to write upload: {exc}"}

        created: list[PackJob] = []
        with self.lock:
            snap_urls = dict(self.provider_urls)
            snap_groups = copy.deepcopy(list(self.provider_groups))
            for name, upload_path, out_rel, job_id in staged:
                job = PackJob(
                    id=job_id,
                    filename=name,
                    source_path=str(upload_path),
                    out_rel=out_rel,
                    status="queued",
                    profile=self.profile,
                    models_enabled=self.models_enabled,
                    provider_urls=snap_urls,
                    provider_groups=snap_groups,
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
        sets: list[str] | None = None
        provider_api_keys: dict[str, str] | None = None
        toml_profile, active_provider = resolve_runtime_profile(job.profile)
        active_model = parse_ui_provider_model(job.profile)
        if job.models_enabled:
            groups = [dict(g) for g in (job.provider_groups or [])]
            # Legacy / session provider_urls still force base_url overrides.
            for name, url in (job.provider_urls or {}).items():
                url_text = str(url or "").strip()
                if not url_text:
                    continue
                found = next((g for g in groups if str(g.get("id")) == str(name)), None)
                if found is not None:
                    found["base_url"] = url_text
                    found["override_base_url"] = True
                else:
                    groups.append(
                        {
                            "id": name,
                            "base_url": url_text,
                            "override_base_url": True,
                            "use_api_key": False,
                            "api_key": "",
                            "models": [],
                        }
                    )
            sets, provider_api_keys = build_job_config_sets(
                groups,
                catalog=profile_catalog(toml_profile),
                active_provider=active_provider,
                active_model=active_model,
            )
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
                "profile": toml_profile,
                "sets": sets,
                "no_model": no_model,
            }
            # Avoid double-write when using real run_to_dir.
            if runner is run_to_dir:
                kwargs["record_history"] = False
            if provider_api_keys:
                kwargs["provider_api_keys"] = provider_api_keys
            try:
                pkg = runner(job.source_path, out_path, **kwargs)
            except TypeError:
                # Test doubles that reject unexpected kwargs.
                kwargs.pop("provider_api_keys", None)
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

    def __init__(
        self,
        *args: Any,
        session: ObserveSession,
        api_only: bool = False,
        **kwargs: Any,
    ) -> None:
        self.session = session
        self.api_only = api_only
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def _request_path(self) -> str:
        """Return a decoded, normalized request path."""
        raw = unquote(urlparse(self.path).path or "/")
        path = normpath(raw)
        if not path.startswith("/"):
            path = "/" + path
        return path

    def _api_port_blocks_ui(self) -> bool:
        """On the service port, only /health and /api/* are allowed."""
        if not self.api_only:
            return False
        path = self._request_path()
        if path.startswith("/api/") or path in {"/", "/health"}:
            return False
        self._send_json(
            {"ok": False, "error": "dashboard is served on the UI port"},
            status=404,
        )
        return True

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

        if self.api_only:
            path = self._request_path()
        if self.api_only and path in {"/", "/health"}:
            self._send_json({"ok": True, "service": "contractpack"})
            return
        if self._api_port_blocks_ui():
            return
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
            self._send_json(obs_facade.history_list(self.session.out_dir, limit=limit, offset=offset))
            return
        if path == "/api/run":
            self._send_json(
                obs_facade.run_summary(
                    self.out_dir,
                    root_out=self.session.out_dir,
                    active_run=self.session.active_rel,
                )
            )
            return
        if path == "/api/events":
            self._send_json(obs_facade.events(self.out_dir))
            return
        if path == "/api/spans":
            self._send_json(obs_facade.spans(self.out_dir, active_run=self.session.active_rel))
            return
        if path == "/api/package":
            self._send_json(obs_facade.package_summary(self.out_dir, active_run=self.session.active_rel))
            return
        if path == "/api/search":
            q = (qs.get("q") or [""])[0]
            self._send_json(obs_facade.search(self.out_dir, q))
            return
        if path == "/api/locate":
            result = self._locate_from_query(qs)
            status = 200 if result.get("ok") else 400
            self._send_json(result, status=status)
            return
        if path == "/api/fields":
            field = (qs.get("field") or [None])[0]
            q = (qs.get("q") or [None])[0]
            try:
                limit = min(500, int((qs.get("limit") or ["100"])[0]))
            except ValueError:
                self._send_json({"ok": False, "error": "invalid limit"}, status=400)
                return
            self._send_json(obs_facade.fields(self.out_dir, field=field, q=q, limit=limit))
            return
        if path == "/api/content":
            kind = (qs.get("kind") or ["clauses"])[0]
            as_view = (qs.get("as") or [""])[0].strip().lower()
            try:
                offset = int((qs.get("offset") or ["0"])[0])
                limit = min(200, int((qs.get("limit") or ["40"])[0]))
            except ValueError:
                self._send_json({"ok": False, "error": "invalid offset/limit"}, status=400)
                return
            q = (qs.get("q") or [None])[0]
            self._send_json(
                obs_facade.content(
                    self.out_dir,
                    kind,
                    offset=offset,
                    limit=limit,
                    q=q,
                    as_view=as_view,
                )
            )
            return
        if path == "/api/clause":
            key = (qs.get("key") or [""])[0]
            self._send_json(obs_facade.clause(self.out_dir, key))
            return
        if path == "/api/unit":
            uid = (qs.get("id") or [""])[0]
            self._send_json(obs_facade.unit(self.out_dir, uid))
            return
        if path == "/api/models":
            self._send_json(obs_facade.models(self.out_dir))
            return
        if path == "/api/model-io":
            unit_id = (qs.get("unit_id") or [""])[0]
            task = (qs.get("task") or [""])[0]
            attempt = (qs.get("attempt") or [""])[0]
            self._send_json(
                obs_facade.model_io(self.out_dir, unit_id=unit_id, task=task, attempt=attempt)
            )
            return
        if path == "/api/export/llm":
            keys = [k for k in ((qs.get("keys") or [""])[0]).split(",") if k]
            units = [u for u in ((qs.get("units") or [""])[0]).split(",") if u]
            self._send_json(
                obs_facade.export_llm(
                    self.out_dir,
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
        if self.api_only:
            self._send_json({"ok": False, "error": "not found"}, status=404)
            return
        return super().do_GET()

    def do_PUT(self) -> None:  # noqa: N802
        if self._api_port_blocks_ui():
            return
        parsed = urlparse(self.path)
        path = self._request_path() if self.api_only else parsed.path
        if path == "/api/settings":
            body = self._read_json_body()
            if body is None:
                return
            result = self.session.update_settings(
                profile=body["profile"] if "profile" in body else None,
                models_enabled=body["models_enabled"] if "models_enabled" in body else None,
                provider_urls=body["provider_urls"] if "provider_urls" in body else None,
                provider_groups=body["provider_groups"] if "provider_groups" in body else None,
            )
            status = 200 if result.get("ok", True) else 400
            self._send_json(result, status=status)
            return
        self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        if self._api_port_blocks_ui():
            return
        parsed = urlparse(self.path)
        path = self._request_path() if self.api_only else parsed.path
        if path == "/api/active-run":
            body = self._read_json_body()
            if body is None:
                return
            result = self.session.set_active_run(body.get("rel"))
            status = 200 if result.get("ok") else 400
            self._send_json(result, status=status)
            return
        if path == "/api/open-file":
            files = self._read_multipart_files()
            if files is None:
                return
            filename, data = files[0]
            result = self.session.open_upload(filename, data)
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
        if path == "/api/locate":
            body = self._read_json_body()
            if body is None:
                return
            result = self._locate_from_mapping(body)
            status = 200 if result.get("ok") else 400
            self._send_json(result, status=status)
            return
        self.send_error(404)

    def _locate_from_query(self, qs: dict[str, list[str]]) -> dict[str, Any]:
        mapping = {k: (v[0] if v else "") for k, v in qs.items()}
        return self._locate_from_mapping(mapping)

    def _locate_from_mapping(self, raw: dict[str, Any]) -> dict[str, Any]:
        page_raw = raw.get("page")
        page: int | None = None
        if page_raw not in {None, ""}:
            try:
                page = int(page_raw)
            except (TypeError, ValueError):
                return {"ok": False, "error": "page must be an integer"}
        char_raw = raw.get("char")
        char: list[int] | None = None
        if isinstance(char_raw, str) and char_raw.strip():
            parts = [p.strip() for p in char_raw.split(",")]
            if len(parts) != 2:
                return {"ok": False, "error": "char must be start,end"}
            try:
                char = [int(parts[0]), int(parts[1])]
            except ValueError:
                return {"ok": False, "error": "char must be start,end"}
        elif isinstance(char_raw, (list, tuple)) and len(char_raw) == 2:
            try:
                char = [int(char_raw[0]), int(char_raw[1])]
            except (TypeError, ValueError):
                return {"ok": False, "error": "char must be [start, end]"}
        return obs_facade.locate(
            self.out_dir,
            exact=(str(raw.get("exact") or "").strip() or None),
            prefix=str(raw.get("prefix") or ""),
            suffix=str(raw.get("suffix") or ""),
            page=page,
            char=char,
            clause_key=(str(raw.get("clause_key") or "").strip() or None),
            slot_id=(str(raw.get("slot_id") or "").strip() or None),
            block_id=(str(raw.get("block_id") or "").strip() or None),
        )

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
    api_port: int | None = None,
    api_host: str | None = None,
) -> int:
    """Block and serve the observe dashboard. Returns 0 on clean shutdown."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if not STATIC_DIR.is_dir() or not DASHBOARD_HTML.is_file():
        raise FileNotFoundError(f"dashboard UI missing under {STATIC_DIR}")
    if api_port is not None and int(api_port) == int(port):
        raise ValueError("api_port must differ from UI port")

    session = ObserveSession(out_dir=out.resolve())
    handler = partial(ObserveHandler, session=session)
    server = ThreadingHTTPServer((host, port), handler)
    url = f"http://{host}:{port}/dashboard.html"
    payload: dict[str, Any] = {"ok": True, "url": url, "out": str(out.resolve())}

    api_server: ThreadingHTTPServer | None = None
    if api_port is not None:
        bind_host = api_host or host
        api_handler = partial(ObserveHandler, session=session, api_only=True)
        api_server = ThreadingHTTPServer((bind_host, int(api_port)), api_handler)
        threading.Thread(target=api_server.serve_forever, name="observe-api", daemon=True).start()
        payload["api_url"] = f"http://{bind_host}:{int(api_port)}"

    print(json.dumps(payload, ensure_ascii=False))

    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(json.dumps({"ok": True, "stopped": True}, ensure_ascii=False))
    finally:
        server.server_close()
        if api_server is not None:
            api_server.shutdown()
            api_server.server_close()
    return 0
