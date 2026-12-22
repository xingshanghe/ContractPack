"""Observe UI settings — SQLite primary store, JSON migration shim."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from contractpack.observe.profiles import (
    discover_profiles,
    is_selectable_profile,
    is_valid_provider_name,
    mask_api_key,
    normalize_provider_group,
    normalize_provider_url,
    parse_ui_provider_profile,
    profile_catalog,
    provider_urls_from_groups,
    providers_view,
    resolve_runtime_profile,
    ui_provider_profile,
)
from contractpack.observe.settings_store import (
    ensure_store,
    legacy_json_path,
)


def settings_path(out_dir: str | Path) -> Path:
    """Legacy JSON path (kept for callers / migration). Prefer SQLite via ensure_store."""
    return legacy_json_path(out_dir)


def load_ui_settings(out_dir: str | Path) -> dict[str, Any]:
    """Load persisted settings from SQLite (migrates JSON / seeds profiles)."""
    store = ensure_store(out_dir)
    data = store.load()
    known = discover_profiles()
    prof = str(data.get("profile") or "").strip()
    groups = list(data.get("provider_groups") or [])
    group_ids = {str(g.get("id") or "") for g in groups if g.get("id")}
    if prof and not is_selectable_profile(prof, known=known):
        prof = known[0] if known else ""
    elif prof:
        ui_prov = parse_ui_provider_profile(prof)
        if ui_prov is not None and ui_prov not in group_ids:
            # Stale @provider selection after the group was deleted.
            prof = known[0] if known else ""
    models_enabled = bool(data.get("models_enabled"))
    if not prof and not models_enabled and known and not groups:
        # Empty store edge — ensure_store should have seeded; keep safe default.
        prof = known[0]
        models_enabled = True
    return {
        "profile": prof,
        "models_enabled": models_enabled,
        "provider_urls": dict(data.get("provider_urls") or {}) or provider_urls_from_groups(groups),
        "provider_groups": groups,
    }


def save_ui_settings(
    out_dir: str | Path,
    *,
    profile: str | None = None,
    models_enabled: bool = False,
    provider_urls: dict[str, str] | None = None,
    provider_groups: list[dict[str, Any]] | None = None,
) -> Path:
    """Persist settings to SQLite. Returns the SQLite path."""
    store = ensure_store(out_dir)
    groups = list(provider_groups or [])
    if provider_urls and not groups:
        # Derive groups from legacy URL map when groups omitted.
        current = store.load()
        groups = [dict(g) for g in (current.get("provider_groups") or [])]
        catalog = profile_catalog(profile)
        patched, _err = _apply_legacy_urls_to_groups(groups, dict(provider_urls), catalog=catalog)
        if patched is not None:
            groups = patched
    store.save(
        profile=profile,
        models_enabled=models_enabled,
        provider_groups=groups,
    )
    return store.path


def _merge_provider_groups(
    current: list[dict[str, Any]],
    updates: Any,
    *,
    catalog: dict[str, Any],
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Merge partial group updates. Returns (groups, error)."""
    if not isinstance(updates, list):
        return None, "provider_groups must be an array"
    by_id: dict[str, dict[str, Any]] = {str(g["id"]): dict(g) for g in current if g.get("id")}
    for item in updates:
        if not isinstance(item, dict):
            return None, "provider_groups entries must be objects"
        group_id = str(item.get("id") or item.get("name") or "").strip()
        if not is_valid_provider_name(group_id):
            return None, f"invalid provider name: {group_id!r}"
        if item.get("delete") or item.get("_delete"):
            by_id.pop(group_id, None)
            continue
        existing = by_id.get(
            group_id,
            {
                "id": group_id,
                "api_key": "",
                "use_api_key": False,
                "base_url": "",
                "override_base_url": False,
                "models": [],
            },
        )
        merged = dict(existing)
        if "use_api_key" in item:
            merged["use_api_key"] = bool(item.get("use_api_key"))
        if "override_base_url" in item:
            merged["override_base_url"] = bool(item.get("override_base_url"))
        if "base_url" in item:
            try:
                url = normalize_provider_url(item.get("base_url"))
            except ValueError as exc:
                return None, str(exc)
            merged["base_url"] = url or ""
            if url:
                merged["override_base_url"] = True
            elif item.get("override_base_url") is False:
                merged["override_base_url"] = False
        if "api_key" in item:
            key_val = item.get("api_key")
            if key_val is not None:
                merged["api_key"] = str(key_val)
        if "models" in item:
            merged["models"] = item.get("models")
        try:
            normalized = normalize_provider_group(merged, catalog=catalog)
        except ValueError as exc:
            return None, str(exc)
        if normalized is None:
            return None, f"invalid provider group: {group_id!r}"
        if "api_key" not in item:
            normalized["api_key"] = str(existing.get("api_key") or "")
        by_id[group_id] = normalized
    names = sorted(by_id.keys(), key=lambda n: (0 if n == "ollama" else 1, n))
    return [by_id[n] for n in names], None


def _apply_legacy_urls_to_groups(
    groups: list[dict[str, Any]],
    provider_urls: dict[str, str | None],
    *,
    catalog: dict[str, Any],
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Apply legacy name→URL patch onto groups."""
    by_id = {str(g["id"]): dict(g) for g in groups}
    for name, raw in provider_urls.items():
        key = str(name).strip()
        if not is_valid_provider_name(key):
            return None, f"invalid provider name: {name!r}"
        try:
            url = normalize_provider_url(raw)
        except ValueError as exc:
            return None, str(exc)
        existing = by_id.get(
            key,
            {
                "id": key,
                "api_key": "",
                "use_api_key": False,
                "base_url": "",
                "override_base_url": False,
                "models": [],
            },
        )
        if url is None:
            existing["base_url"] = ""
            existing["override_base_url"] = False
        else:
            existing["base_url"] = url
            existing["override_base_url"] = True
        try:
            normalized = normalize_provider_group(existing, catalog=catalog)
        except ValueError as exc:
            return None, str(exc)
        if normalized is None:
            return None, f"invalid provider name: {name!r}"
        normalized["api_key"] = str(existing.get("api_key") or "")
        by_id[key] = normalized
    names = sorted(by_id.keys(), key=lambda n: (0 if n == "ollama" else 1, n))
    return [by_id[n] for n in names], None


def update_ui_settings(
    out_dir: str | Path,
    *,
    profile: Any = None,
    models_enabled: Any = None,
    provider_urls: Any = None,
    provider_groups: Any = None,
) -> dict[str, Any]:
    """Merge updates into SQLite settings and return a settings catalog payload."""
    current = load_ui_settings(out_dir)
    next_profile = current["profile"] or None
    next_models = bool(current["models_enabled"])
    next_groups: list[dict[str, Any]] = [dict(g) for g in (current.get("provider_groups") or [])]

    if profile is not None:
        prof = str(profile).strip()
        if prof == "":
            next_profile = None
        else:
            known = discover_profiles()
            ui_prov = parse_ui_provider_profile(prof)
            if ui_prov is not None:
                group_ids = {str(g.get("id") or "") for g in next_groups if g.get("id")}
                if ui_prov not in group_ids:
                    return {"ok": False, "error": f"unknown provider: {ui_prov}"}
                # Keep full "@provider" / "@provider::model" value as selected.
                next_profile = prof
            elif not is_selectable_profile(prof, known=known):
                return {"ok": False, "error": f"unknown profile: {prof}"}
            else:
                next_profile = prof
        if models_enabled is None:
            next_models = bool(next_profile)
    if models_enabled is not None:
        next_models = bool(models_enabled)

    catalog = profile_catalog(resolve_runtime_profile(next_profile)[0])

    if provider_groups is not None:
        merged, err = _merge_provider_groups(next_groups, provider_groups, catalog=catalog)
        if err:
            return {"ok": False, "error": err}
        assert merged is not None
        next_groups = merged
        # Drop stale @provider selection if that group was deleted.
        ui_prov = parse_ui_provider_profile(next_profile)
        if ui_prov is not None:
            group_ids = {str(g.get("id") or "") for g in next_groups if g.get("id")}
            if ui_prov not in group_ids:
                known = discover_profiles()
                next_profile = known[0] if known else None

    if provider_urls is not None:
        if not isinstance(provider_urls, dict):
            return {"ok": False, "error": "provider_urls must be an object"}
        patched, err = _apply_legacy_urls_to_groups(
            next_groups,
            provider_urls,
            catalog=catalog,
        )
        if err:
            return {"ok": False, "error": err}
        assert patched is not None
        next_groups = patched

    next_urls = provider_urls_from_groups(next_groups)

    try:
        save_ui_settings(
            out_dir,
            profile=next_profile,
            models_enabled=next_models,
            provider_urls=next_urls,
            provider_groups=next_groups,
        )
    except OSError as exc:
        return {"ok": False, "error": f"failed to persist settings: {exc}"}

    return ui_settings_payload(out_dir)


def build_profile_options(
    catalog: dict[str, Any] | None = None,
    *,
    provider_groups: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    """Left dropdown options — mirror right-side provider groups when present.

    Each enabled model from ``provider_groups`` becomes one option, grouped by
    provider id. When a TOML profile already targets the same provider+model,
    reuse that profile name; otherwise use ``@<provider>::<model>``.
    """
    cat = catalog if catalog is not None else profile_catalog(None)
    options: list[dict[str, str]] = []

    # (provider, model) → (profile_name, label) for first matching TOML profile.
    profile_by_pm: dict[tuple[str, str], tuple[str, str]] = {}
    for p in cat.get("profiles") or []:
        name = str(p.get("name") or "").strip()
        if not name:
            continue
        label = str(p.get("label") or name)
        for row in p.get("models") or []:
            if not isinstance(row, dict):
                continue
            prov = str(row.get("provider") or "").strip()
            model = str(row.get("model") or "").strip()
            if prov and model and (prov, model) not in profile_by_pm:
                profile_by_pm[(prov, model)] = (name, label)

    groups = [g for g in (provider_groups or []) if isinstance(g, dict)]
    if groups:
        used_profiles: set[str] = set()
        for group in groups:
            gid = str(group.get("id") or "").strip()
            if not is_valid_provider_name(gid):
                continue
            enabled = [
                str(m.get("name") or "").strip()
                for m in (group.get("models") or [])
                if isinstance(m, dict)
                and m.get("enabled", True)
                and str(m.get("name") or "").strip()
            ]
            if not enabled:
                options.append(
                    {
                        "name": ui_provider_profile(gid),
                        "label": gid,
                        "group": gid,
                    }
                )
                continue
            for model in enabled:
                matched = profile_by_pm.get((gid, model))
                if matched and matched[0] not in used_profiles:
                    pname, plabel = matched
                    used_profiles.add(pname)
                    options.append(
                        {
                            "name": pname,
                            "label": plabel,
                            "group": gid,
                        }
                    )
                else:
                    options.append(
                        {
                            "name": ui_provider_profile(gid, model),
                            "label": f"{gid} · {model}",
                            "group": gid,
                        }
                    )
    else:
        for p in cat.get("profiles") or []:
            name = str(p.get("name") or "").strip()
            if not name:
                continue
            models = p.get("models") or []
            provider = ""
            if models and isinstance(models[0], dict):
                provider = str(models[0].get("provider") or "").strip()
            if not provider:
                provider = name
            options.append(
                {
                    "name": name,
                    "label": str(p.get("label") or name),
                    "group": provider,
                }
            )

    options.append({"name": "", "label": "", "group": ""})
    return options


def ui_settings_payload(out_dir: str | Path) -> dict[str, Any]:
    """Offline settings view (no live jobs) — same shape keys as session settings."""
    data = load_ui_settings(out_dir)
    groups = list(data.get("provider_groups") or [])
    catalog = profile_catalog(resolve_runtime_profile(data.get("profile") or None)[0])
    selected = catalog.get("selected")
    providers = providers_view(
        catalog,
        provider_urls=data.get("provider_urls") or {},
        provider_groups=groups,
    )
    profiles = discover_profiles()
    store = ensure_store(out_dir)
    return {
        "ok": True,
        "profiles": list(profiles) + [""],
        "profile_options": build_profile_options(catalog, provider_groups=groups),
        "profile": data.get("profile") or "",
        "models_enabled": bool(data.get("models_enabled")),
        "models": (selected or {}).get("models") or [],
        "providers": providers,
        "provider_urls": dict(data.get("provider_urls") or {}),
        "provider_groups": [
            {
                "id": g["id"],
                "use_api_key": bool(g.get("use_api_key")),
                "override_base_url": bool(g.get("override_base_url")),
                "base_url": str(g.get("base_url") or ""),
                "has_api_key": bool(g.get("api_key")),
                "api_key_masked": mask_api_key(str(g.get("api_key") or "")),
                "models": list(g.get("models") or []),
            }
            for g in groups
        ],
        "out": str(Path(out_dir).resolve()),
        "settings_db": str(store.path),
        "jobs": [],
        "job_summary": {"total": 0, "queued": 0, "running": 0, "done": 0, "error": 0},
        "history_db": None,
        "history_count": 0,
        "active_run": "",
    }
