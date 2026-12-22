"""Profile discovery and catalog (shared by UI / CLI / HTTP)."""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

_URL_RE = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)
# Unicode letters/digits (incl. Chinese) plus _ - ; no '.' (breaks dotted --set paths).
_PROVIDER_NAME_RE = re.compile(r"[\w-]{1,64}", re.UNICODE)
# UI-only engine selection: "@阿里百炼" or "@alibailian::qwen3.5-27b".
_UI_PROVIDER_PROFILE_PREFIX = "@"
_UI_PROVIDER_MODEL_SEP = "::"
# Block cloud metadata / link-local SSRF targets while allowing remote APIs.
_BLOCKED_HOSTS = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
    }
)


def is_valid_provider_name(name: str) -> bool:
    """True when ``name`` is a safe provider / group id (ASCII or CJK, etc.)."""
    text = (name or "").strip()
    return bool(text) and _PROVIDER_NAME_RE.fullmatch(text) is not None


def ui_provider_profile(provider_id: str, model: str | None = None) -> str:
    """Build the synthetic profile value for a UI provider group / model."""
    base = f"{_UI_PROVIDER_PROFILE_PREFIX}{provider_id}"
    model_text = (model or "").strip()
    if model_text:
        return f"{base}{_UI_PROVIDER_MODEL_SEP}{model_text}"
    return base


def parse_ui_provider_profile(profile: str | None) -> str | None:
    """Return provider id when ``profile`` is ``@<provider>`` or ``@<provider>::<model>``."""
    text = (profile or "").strip()
    if not text.startswith(_UI_PROVIDER_PROFILE_PREFIX):
        return None
    body = text[len(_UI_PROVIDER_PROFILE_PREFIX) :].strip()
    provider_id = body.split(_UI_PROVIDER_MODEL_SEP, 1)[0].strip()
    return provider_id if is_valid_provider_name(provider_id) else None


def parse_ui_provider_model(profile: str | None) -> str | None:
    """Return pinned model when ``profile`` is ``@<provider>::<model>``."""
    text = (profile or "").strip()
    if not text.startswith(_UI_PROVIDER_PROFILE_PREFIX):
        return None
    body = text[len(_UI_PROVIDER_PROFILE_PREFIX) :].strip()
    if _UI_PROVIDER_MODEL_SEP not in body:
        return None
    model = body.split(_UI_PROVIDER_MODEL_SEP, 1)[1].strip()
    if not model or len(model) > 200:
        return None
    return model


def is_selectable_profile(profile: str, *, known: list[str] | set[str]) -> bool:
    """True for a TOML profile name or a ``@provider`` UI engine selection."""
    text = (profile or "").strip()
    if not text:
        return False
    if text in known:
        return True
    return parse_ui_provider_profile(text) is not None


def resolve_runtime_profile(profile: str | None) -> tuple[str | None, str | None]:
    """Map UI profile to ``(toml_profile, active_ui_provider)``.

    ``@阿里百炼`` / ``@alibailian::qwen3.5-27b`` → first TOML profile + provider id.
    Plain TOML names pass through unchanged.
    """
    ui_prov = parse_ui_provider_profile(profile)
    if ui_prov is not None:
        known = discover_profiles()
        return (known[0] if known else None), ui_prov
    text = (profile or "").strip()
    return (text or None), None


def profile_alias_rows(profile_name: str | None) -> list[dict[str, str]]:
    """All alias rows from a profile TOML (no model-name dedupe).

    ``profile_catalog`` collapses aliases that share a model id for UI display;
    pack-time remaps need every alias key (``small``, ``mid``, …).
    """
    data = load_profile_toml(profile_name) if profile_name else {}
    aliases = (data.get("models") or {}).get("aliases") or {}
    rows: list[dict[str, str]] = []
    for alias_name, alias in aliases.items():
        if not isinstance(alias, dict):
            continue
        name = str(alias_name).strip()
        if not name:
            continue
        rows.append(
            {
                "alias": name,
                "model": str(alias.get("model") or "").strip(),
                "provider": str(alias.get("provider") or "").strip(),
                "model_ver": str(alias.get("model_ver") or alias.get("model") or "").strip(),
            }
        )
    return rows


def profile_search_roots() -> list[Path]:
    return [
        Path.cwd(),
        Path(__file__).resolve().parents[2],
    ]


def discover_profiles() -> list[str]:
    """Return sorted profile names from contractpack.<name>.toml near cwd / repo root."""
    names: set[str] = set()
    for root in profile_search_roots():
        for path in root.glob("contractpack.*.toml"):
            stem = path.name
            if not stem.startswith("contractpack.") or not stem.endswith(".toml"):
                continue
            mid = stem[len("contractpack.") : -len(".toml")]
            if mid:
                names.add(mid)
    return sorted(names)


def find_profile_path(name: str) -> Path | None:
    """Locate ``contractpack.<name>.toml`` using the same search order as config load."""
    prof = (name or "").strip()
    if not prof:
        return None
    for root in profile_search_roots():
        candidate = root / f"contractpack.{prof}.toml"
        if candidate.is_file():
            return candidate
    return None


def load_profile_toml(name: str) -> dict[str, Any]:
    path = find_profile_path(name)
    if path is None:
        return {}
    try:
        import tomllib
    except ImportError:  # pragma: no cover
        import tomli as tomllib  # type: ignore[no-redef]
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def profile_catalog(name: str | None = None) -> dict[str, Any]:
    """Describe profile models in Ollama-style ``model:tag`` form plus providers."""
    profiles: list[dict[str, Any]] = []
    for prof in discover_profiles():
        data = load_profile_toml(prof)
        models_cfg = data.get("models") or {}
        aliases = models_cfg.get("aliases") or {}
        providers_cfg = models_cfg.get("providers") or {}
        models: list[dict[str, Any]] = []
        seen: set[str] = set()
        for alias_name, alias in aliases.items():
            if not isinstance(alias, dict):
                continue
            model = str(alias.get("model") or "").strip()
            if not model or model in seen:
                continue
            seen.add(model)
            models.append(
                {
                    "alias": str(alias_name),
                    "model": model,
                    "provider": str(alias.get("provider") or ""),
                    "model_ver": str(alias.get("model_ver") or model),
                }
            )
        providers: list[dict[str, Any]] = []
        for prov_name, prov in providers_cfg.items():
            if not isinstance(prov, dict):
                continue
            providers.append(
                {
                    "name": str(prov_name),
                    "type": str(prov.get("type") or ""),
                    "base_url": str(prov.get("base_url") or ""),
                }
            )
        primary = models[0]["model"] if models else ""
        label = f"{prof} · {primary}" if primary else prof
        profiles.append(
            {
                "name": prof,
                "label": label,
                "models": models,
                "providers": providers,
            }
        )
    selected = next((p for p in profiles if p["name"] == (name or "")), None)
    return {"profiles": profiles, "selected": selected}


def normalize_provider_url(raw: Any) -> str | None:
    """Return cleaned http(s) URL or None if empty; raise ValueError if invalid.

    Allows remote hosts for BYO OpenAI-compatible APIs. Blocks empty hosts and
    common cloud-metadata / link-local SSRF targets.
    """
    text = str(raw or "").strip()
    if not text:
        return None
    if len(text) > 300:
        raise ValueError("provider URL too long")
    if not _URL_RE.match(text):
        raise ValueError(f"invalid provider URL: {text}")
    parsed = urlparse(text)
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError(f"invalid provider URL host: {text}")
    if host in _BLOCKED_HOSTS:
        raise ValueError(f"provider URL host not allowed: {host!r}")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return text.rstrip("/")
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        raise ValueError(f"provider URL host not allowed: {host!r}")
    # Explicitly block AWS/GCP/Azure metadata IPv4.
    if host == "169.254.169.254" or host == "fd00:ec2::254":
        raise ValueError(f"provider URL host not allowed: {host!r}")
    return text.rstrip("/")


def seed_models_for_provider(catalog: dict[str, Any], provider_name: str) -> list[dict[str, Any]]:
    """Unique model names used by aliases pointing at ``provider_name``."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for prof in catalog.get("profiles") or []:
        for model in prof.get("models") or []:
            if str(model.get("provider") or "") != provider_name:
                continue
            name = str(model.get("model") or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            out.append({"name": name, "enabled": True})
    return out


def _aliases_for_provider(catalog: dict[str, Any], provider_name: str) -> list[str]:
    """Ordered alias names for a provider (selected profile first, then others)."""
    ordered: list[str] = []
    seen: set[str] = set()
    selected = catalog.get("selected")
    bags = []
    if selected:
        bags.append(selected.get("models") or [])
    for prof in catalog.get("profiles") or []:
        if selected and prof is selected:
            continue
        bags.append(prof.get("models") or [])
    for bag in bags:
        for model in bag:
            if str(model.get("provider") or "") != provider_name:
                continue
            alias = str(model.get("alias") or "").strip()
            if not alias or alias in seen:
                continue
            seen.add(alias)
            ordered.append(alias)
    return ordered


def normalize_provider_group(
    raw: Any,
    *,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Validate/normalize one provider group; return None if id empty/invalid."""
    if not isinstance(raw, dict):
        return None
    group_id = str(raw.get("id") or raw.get("name") or "").strip()
    if not is_valid_provider_name(group_id):
        return None

    override = bool(raw.get("override_base_url", False))
    use_key = bool(raw.get("use_api_key", False))
    api_key = str(raw.get("api_key") or "")
    # Sentinel from API updates: None means "leave unchanged" handled by caller;
    # here we only normalize stored shapes.
    if "api_key" in raw and raw.get("api_key") is None:
        api_key = ""

    base_url = ""
    if "base_url" in raw:
        try:
            url = normalize_provider_url(raw.get("base_url"))
        except ValueError:
            raise
        base_url = url or ""
        if base_url:
            override = True

    models_raw = raw.get("models")
    models: list[dict[str, Any]] = []
    if isinstance(models_raw, list):
        seen: set[str] = set()
        for item in models_raw:
            if isinstance(item, str):
                name = item.strip()
                enabled = True
            elif isinstance(item, dict):
                name = str(item.get("name") or item.get("model") or "").strip()
                enabled = bool(item.get("enabled", True))
            else:
                continue
            if not name or len(name) > 200 or name in seen:
                continue
            seen.add(name)
            models.append({"name": name, "enabled": enabled})
    elif catalog is not None:
        models = seed_models_for_provider(catalog, group_id)

    return {
        "id": group_id,
        "api_key": api_key,
        "use_api_key": use_key,
        "base_url": base_url,
        "override_base_url": override if base_url else False,
        "models": models,
    }


def provider_urls_from_groups(groups: list[dict[str, Any]]) -> dict[str, str]:
    """Derive legacy provider_urls map from groups with override enabled."""
    out: dict[str, str] = {}
    for g in groups:
        if not g.get("override_base_url"):
            continue
        url = str(g.get("base_url") or "").strip()
        if url:
            out[str(g["id"])] = url
    return out


def mask_api_key(key: str) -> str:
    text = str(key or "")
    if not text:
        return ""
    if len(text) <= 4:
        return "•" * len(text)
    return "•" * max(8, len(text) - 4) + text[-4:]


def providers_view(
    catalog: dict[str, Any],
    *,
    provider_urls: dict[str, str] | None = None,
    provider_groups: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Merge profile providers with group overrides (Ollama-first). Public view masks keys."""
    by_name: dict[str, dict[str, Any]] = {}
    for prof in catalog.get("profiles") or []:
        for prov in prof.get("providers") or []:
            name = prov.get("name") or ""
            if not name:
                continue
            entry = by_name.setdefault(
                name,
                {
                    "name": name,
                    "type": prov.get("type") or "",
                    "default_base_url": prov.get("base_url") or "",
                    "base_url": prov.get("base_url") or "",
                    "override_base_url": False,
                    "use_api_key": False,
                    "has_api_key": False,
                    "api_key_masked": "",
                    "models": seed_models_for_provider(catalog, str(name)),
                    "aliases": _aliases_for_provider(catalog, str(name)),
                },
            )
            if not entry.get("default_base_url") and prov.get("base_url"):
                entry["default_base_url"] = prov.get("base_url")
                entry["base_url"] = prov.get("base_url")
    if "ollama" not in by_name:
        by_name["ollama"] = {
            "name": "ollama",
            "type": "openai_compat",
            "default_base_url": "http://127.0.0.1:11434/v1",
            "base_url": "http://127.0.0.1:11434/v1",
            "override_base_url": False,
            "use_api_key": False,
            "has_api_key": False,
            "api_key_masked": "",
            "models": seed_models_for_provider(catalog, "ollama")
            or [{"name": "llama3.2:latest", "enabled": True}],
            "aliases": _aliases_for_provider(catalog, "ollama"),
        }

    groups_by_id: dict[str, dict[str, Any]] = {}
    for g in provider_groups or []:
        if isinstance(g, dict) and g.get("id"):
            groups_by_id[str(g["id"])] = g

    # Legacy URL map fills groups that lack an entry.
    for name, url in (provider_urls or {}).items():
        if name not in groups_by_id:
            groups_by_id[name] = {
                "id": name,
                "api_key": "",
                "use_api_key": False,
                "base_url": url,
                "override_base_url": True,
                "models": None,
            }

    for name, group in groups_by_id.items():
        entry = by_name.get(name)
        if entry is None:
            entry = {
                "name": name,
                "type": "openai_compat",
                "default_base_url": "",
                "base_url": "",
                "override_base_url": False,
                "use_api_key": False,
                "has_api_key": False,
                "api_key_masked": "",
                "models": seed_models_for_provider(catalog, name),
                "aliases": _aliases_for_provider(catalog, name),
            }
            by_name[name] = entry
        override = bool(group.get("override_base_url"))
        base_url = str(group.get("base_url") or "").strip()
        if override and base_url:
            entry["base_url"] = base_url
            entry["override_base_url"] = True
        elif override and not base_url:
            entry["override_base_url"] = True
        key = str(group.get("api_key") or "")
        entry["use_api_key"] = bool(group.get("use_api_key"))
        entry["has_api_key"] = bool(key)
        entry["api_key_masked"] = mask_api_key(key) if key else ""
        models = group.get("models")
        filtered: list[dict[str, Any]] = []
        if isinstance(models, list):
            filtered = [
                {
                    "name": str(m.get("name") if isinstance(m, dict) else m),
                    "enabled": bool(m.get("enabled", True)) if isinstance(m, dict) else True,
                }
                for m in models
                if (isinstance(m, dict) and str(m.get("name") or "").strip())
                or (isinstance(m, str) and m.strip())
            ]
        if filtered:
            entry["models"] = filtered
        elif not entry.get("models"):
            entry["models"] = seed_models_for_provider(catalog, name)

    names = sorted(by_name.keys(), key=lambda n: (0 if n == "ollama" else 1, n))
    return [by_name[n] for n in names]
