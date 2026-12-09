"""SQLite-backed observe UI settings (provider groups / models / keys)."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

from contractpack.observe.history import default_history_path
from contractpack.observe.profiles import (
    normalize_provider_group,
    normalize_provider_url,
    profile_catalog,
    provider_urls_from_groups,
    providers_view,
    seed_models_for_provider,
)

_PROVIDER_NAME_RE = re.compile(r"[A-Za-z0-9_.-]+")
_SETTINGS_VERSION = 4


def default_settings_db_path(out_dir: str | Path) -> Path:
    """Prefer ``workspace/output/settings.sqlite`` (sibling of history.sqlite)."""
    hist = default_history_path(out_dir)
    return hist.with_name("settings.sqlite")


def legacy_json_path(out_dir: str | Path) -> Path:
    return Path(out_dir) / "_observe_ui.json"


class SettingsStore:
    """Thread-safe SQLite store for profile + provider group settings."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ui_meta (
                  id INTEGER PRIMARY KEY CHECK (id = 1),
                  version INTEGER NOT NULL DEFAULT 4,
                  profile TEXT NOT NULL DEFAULT '',
                  models_enabled INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS provider_groups (
                  id TEXT PRIMARY KEY,
                  api_key TEXT NOT NULL DEFAULT '',
                  use_api_key INTEGER NOT NULL DEFAULT 0,
                  base_url TEXT NOT NULL DEFAULT '',
                  override_base_url INTEGER NOT NULL DEFAULT 0,
                  sort_order INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS provider_models (
                  provider_id TEXT NOT NULL,
                  name TEXT NOT NULL,
                  enabled INTEGER NOT NULL DEFAULT 1,
                  sort_order INTEGER NOT NULL DEFAULT 0,
                  PRIMARY KEY (provider_id, name),
                  FOREIGN KEY (provider_id) REFERENCES provider_groups(id) ON DELETE CASCADE
                )
                """
            )
            row = conn.execute("SELECT id FROM ui_meta WHERE id = 1").fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO ui_meta (id, version, profile, models_enabled) VALUES (1, ?, '', 0)",
                    (_SETTINGS_VERSION,),
                )
            try:
                self.path.chmod(0o600)
            except OSError:
                pass

    def load(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            meta = conn.execute(
                "SELECT version, profile, models_enabled FROM ui_meta WHERE id = 1"
            ).fetchone()
            groups_rows = conn.execute(
                "SELECT id, api_key, use_api_key, base_url, override_base_url "
                "FROM provider_groups ORDER BY sort_order ASC, id ASC"
            ).fetchall()
            models_rows = conn.execute(
                "SELECT provider_id, name, enabled, sort_order "
                "FROM provider_models ORDER BY sort_order ASC, name ASC"
            ).fetchall()

        models_by_prov: dict[str, list[dict[str, Any]]] = {}
        for row in models_rows:
            models_by_prov.setdefault(str(row["provider_id"]), []).append(
                {"name": str(row["name"]), "enabled": bool(row["enabled"])}
            )

        groups: list[dict[str, Any]] = []
        for row in groups_rows:
            gid = str(row["id"])
            groups.append(
                {
                    "id": gid,
                    "api_key": str(row["api_key"] or ""),
                    "use_api_key": bool(row["use_api_key"]),
                    "base_url": str(row["base_url"] or ""),
                    "override_base_url": bool(row["override_base_url"]),
                    "models": list(models_by_prov.get(gid) or []),
                }
            )

        profile = str(meta["profile"] or "") if meta else ""
        models_enabled = bool(meta["models_enabled"]) if meta else False
        return {
            "profile": profile,
            "models_enabled": models_enabled,
            "provider_groups": groups,
            "provider_urls": provider_urls_from_groups(groups),
        }

    def save(
        self,
        *,
        profile: str | None = None,
        models_enabled: bool = False,
        provider_groups: list[dict[str, Any]] | None = None,
    ) -> None:
        groups = list(provider_groups or [])
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ui_meta (id, version, profile, models_enabled)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  version=excluded.version,
                  profile=excluded.profile,
                  models_enabled=excluded.models_enabled
                """,
                (_SETTINGS_VERSION, profile or "", 1 if models_enabled else 0),
            )
            conn.execute("DELETE FROM provider_models")
            conn.execute("DELETE FROM provider_groups")
            for idx, group in enumerate(groups):
                gid = str(group.get("id") or "").strip()
                if not gid or not _PROVIDER_NAME_RE.fullmatch(gid):
                    continue
                conn.execute(
                    """
                    INSERT INTO provider_groups
                      (id, api_key, use_api_key, base_url, override_base_url, sort_order)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        gid,
                        str(group.get("api_key") or ""),
                        1 if group.get("use_api_key") else 0,
                        str(group.get("base_url") or ""),
                        1 if group.get("override_base_url") else 0,
                        idx,
                    ),
                )
                for m_idx, model in enumerate(group.get("models") or []):
                    if isinstance(model, str):
                        name = model.strip()
                        enabled = True
                    elif isinstance(model, dict):
                        name = str(model.get("name") or "").strip()
                        enabled = bool(model.get("enabled", True))
                    else:
                        continue
                    if not name or len(name) > 200:
                        continue
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO provider_models
                          (provider_id, name, enabled, sort_order)
                        VALUES (?, ?, ?, ?)
                        """,
                        (gid, name, 1 if enabled else 0, m_idx),
                    )
            try:
                self.path.chmod(0o600)
            except OSError:
                pass

    def is_empty(self) -> bool:
        with self._lock, self._connect() as conn:
            meta = conn.execute(
                "SELECT profile, models_enabled FROM ui_meta WHERE id = 1"
            ).fetchone()
            n_groups = conn.execute("SELECT COUNT(*) AS c FROM provider_groups").fetchone()
        if meta is None:
            return True
        if str(meta["profile"] or "") or bool(meta["models_enabled"]):
            return False
        return int(n_groups["c"] if n_groups else 0) == 0


def seed_groups_from_catalog(catalog: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Build provider groups from discovered profiles (models + default URLs)."""
    cat = catalog if catalog is not None else profile_catalog(None)
    by_name: dict[str, dict[str, Any]] = {}
    for prov in providers_view(cat, provider_groups=[]):
        name = str(prov.get("name") or "").strip()
        if not name:
            continue
        models = list(prov.get("models") or []) or seed_models_for_provider(cat, name)
        by_name[name] = {
            "id": name,
            "api_key": "",
            "use_api_key": False,
            "base_url": str(prov.get("base_url") or prov.get("default_base_url") or ""),
            "override_base_url": False,
            "models": models,
        }
        # Default URL is catalog default — don't mark override until user edits.
        by_name[name]["base_url"] = str(prov.get("default_base_url") or by_name[name]["base_url"])
    names = sorted(by_name.keys(), key=lambda n: (0 if n == "ollama" else 1, n))
    return [by_name[n] for n in names]


def migrate_legacy_json(out_dir: str | Path, store: SettingsStore) -> bool:
    """Import ``_observe_ui.json`` into SQLite once. Returns True if migrated."""
    path = legacy_json_path(out_dir)
    if not path.is_file():
        return False
    if not store.is_empty():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False

    from contractpack.observe.profiles import discover_profiles

    known = discover_profiles()
    prof = str(data.get("profile") or "").strip()
    version = int(data.get("version") or 1)
    models_enabled = bool(data.get("models_enabled")) if "models_enabled" in data else bool(prof)
    # Pre-v3 empty + models off → first profile (same as legacy JSON loader).
    if version < 3 and not prof and not models_enabled and known:
        prof = known[0]
        models_enabled = True
    if prof and prof not in known:
        prof = known[0] if known else ""
    catalog = profile_catalog(prof or None)

    urls: dict[str, str] = {}
    raw_urls = data.get("provider_urls") or {}
    if isinstance(raw_urls, dict):
        for name, raw in raw_urls.items():
            try:
                url = normalize_provider_url(raw)
            except ValueError:
                continue
            if url:
                urls[str(name)] = url

    groups: list[dict[str, Any]] = []
    raw_groups = data.get("provider_groups")
    if isinstance(raw_groups, list) and raw_groups:
        for item in raw_groups:
            try:
                g = normalize_provider_group(item, catalog=catalog)
            except ValueError:
                continue
            if g is not None:
                groups.append(g)
    else:
        groups = seed_groups_from_catalog(catalog)
        for name, url in urls.items():
            found = next((g for g in groups if g["id"] == name), None)
            if found:
                found["base_url"] = url
                found["override_base_url"] = True
            else:
                try:
                    g = normalize_provider_group(
                        {
                            "id": name,
                            "base_url": url,
                            "override_base_url": True,
                            "models": None,
                        },
                        catalog=catalog,
                    )
                except ValueError:
                    continue
                if g is not None:
                    groups.append(g)

    # Ensure seeded models when a group has none.
    for g in groups:
        if not g.get("models"):
            g["models"] = seed_models_for_provider(catalog, str(g["id"]))

    if not groups and known:
        groups = seed_groups_from_catalog(catalog)

    store.save(profile=prof or None, models_enabled=models_enabled, provider_groups=groups)
    return True


def ensure_store(out_dir: str | Path) -> SettingsStore:
    """Open settings DB, migrate JSON if needed, seed profile models when empty."""
    store = SettingsStore(default_settings_db_path(out_dir))
    migrate_legacy_json(out_dir, store)
    data = store.load()
    from contractpack.observe.profiles import discover_profiles

    known = discover_profiles()
    catalog = profile_catalog(data.get("profile") or None)

    # Fresh DB with no groups → seed from profiles (llama3.2 / qwen3:4b under ollama).
    if not data.get("provider_groups"):
        groups = seed_groups_from_catalog(catalog) if known else []
        profile = str(data.get("profile") or "")
        models_enabled = bool(data.get("models_enabled"))
        if not profile and known:
            profile = known[0]
            models_enabled = True
        store.save(
            profile=profile or None,
            models_enabled=models_enabled,
            provider_groups=groups,
        )
        return store

    # Backfill only empty model lists (do not re-add models the user deleted).
    changed = False
    groups = [dict(g) for g in data.get("provider_groups") or []]
    for g in groups:
        if g.get("models"):
            continue
        seeded = seed_models_for_provider(catalog, str(g["id"]))
        if seeded:
            g["models"] = seeded
            changed = True
    if changed:
        store.save(
            profile=data.get("profile") or None,
            models_enabled=bool(data.get("models_enabled")),
            provider_groups=groups,
        )
    return store
