"""Config load / merge / validate / identity fingerprint."""

from __future__ import annotations

import copy
import os
import sys
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

ModelsMode = Literal["off", "auto", "on"]

from jsonschema import Draft202012Validator

from contractpack.config_defaults import CONFIG_SCHEMA_VER, DEFAULT_CONFIG
from contractpack.errors import ReasonCode, RejectError
from contractpack.hashing import canonical_dumps, sha256_hex
from contractpack.tasks.registry import KNOWN_TASK_IDS

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]

DOC_ROLES = frozenset({"contract", "tender", "bid_response"})
DEFAULT_DOC_ROLE = "contract"
MODELS_MODES = frozenset({"off", "auto", "on"})
DEFAULT_MODELS_MODE = "auto"


@dataclass(frozen=True)
class EngineSettings:
    max_bytes: int = 200 * 1024 * 1024
    fail_fast: bool = False


PDF_GEOMETRY_MODES = frozenset({"auto", "on", "off"})
DEFAULT_PDF_GEOMETRY = "auto"


@dataclass(frozen=True)
class RouteSettings:
    rules_ver: str = "rules-1.0.0"
    pdf_text_full: float = 0.80
    pdf_text_min: float = 0.05
    chars_per_page: int = 1800
    max_pages: int = 800
    ocr_engine: str = "auto"  # auto | paddle | tesseract | none
    ocr_lang: str = "chi_sim+eng"
    ocr_dpi: int = 200
    pdf_geometry: str = DEFAULT_PDF_GEOMETRY  # auto | on | off


@dataclass(frozen=True)
class ParseSettings:
    stages: tuple[str, ...] = ("S0", "S1", "S2", "S3", "S4", "S5", "S6")
    models: ModelsMode = DEFAULT_MODELS_MODE  # off | auto | on
    doc_role: str = DEFAULT_DOC_ROLE
    heading_threshold: float = 0.60
    heading_ambiguous_low: float = 0.35
    orphan_confidence: float = 0.60
    orphan_salvage: bool = True
    orphan_salvage_min_chars: int = 20
    slot_min_confidence: float = 0.60
    slot_fuzzy: float = 0.95
    max_clause_chars: int = 8000
    units_budget: int = 2400
    chars_per_token: float = 1.6


@dataclass(frozen=True)
class ProviderSettings:
    type: str
    base_url: str | None = None
    api_key_env: str | None = None
    api_key: str | None = None
    timeout_s: float = 60.0
    fixture_dir: str | None = None


@dataclass(frozen=True)
class AliasSettings:
    provider: str
    model: str
    model_ver: str
    context_window: int
    json_schema: bool = True
    vision: bool = False
    grammar: str = "json_schema"


@dataclass(frozen=True)
class TaskOverride:
    model: str | None = None
    escalate_to: str | None = None
    batch_max: int | None = None
    budget_in: int | None = None
    budget_out: int | None = None
    timeout_s: float | None = None
    temperature: float | None = None
    seed: int | None = None


@dataclass(frozen=True)
class ModelsSettings:
    gpu_concurrency: int = 8
    doc_concurrency: int = 2
    timeout_s: float = 60.0
    providers: dict[str, ProviderSettings] = field(default_factory=dict)
    aliases: dict[str, AliasSettings] = field(default_factory=dict)
    tasks: dict[str, TaskOverride] = field(default_factory=dict)


@dataclass(frozen=True)
class CacheSettings:
    enabled: bool = True
    backend: str = "memory"
    dir: str = ".contractpack/cache"
    ttl_days: int = 180
    store_failures: bool = False


@dataclass(frozen=True)
class TelemetrySettings:
    log_jsonl: bool = True
    store_prompts: bool = False
    store_responses: bool = False
    otel: bool = False
    redact_pii: bool = True


@dataclass(frozen=True)
class Config:
    engine: EngineSettings = field(default_factory=EngineSettings)
    route: RouteSettings = field(default_factory=RouteSettings)
    parse: ParseSettings = field(default_factory=ParseSettings)
    models: ModelsSettings = field(default_factory=ModelsSettings)
    cache: CacheSettings = field(default_factory=CacheSettings)
    telemetry: TelemetrySettings = field(default_factory=TelemetrySettings)
    config_schema_ver: str = CONFIG_SCHEMA_VER

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": asdict(self.engine),
            "route": asdict(self.route),
            "parse": {
                **asdict(self.parse),
                "stages": list(self.parse.stages),
            },
            "models": {
                "gpu_concurrency": self.models.gpu_concurrency,
                "doc_concurrency": self.models.doc_concurrency,
                "timeout_s": self.models.timeout_s,
                "providers": {k: asdict(v) for k, v in self.models.providers.items()},
                "aliases": {k: asdict(v) for k, v in self.models.aliases.items()},
                "tasks": {k: asdict(v) for k, v in self.models.tasks.items()},
            },
            "cache": asdict(self.cache),
            "telemetry": asdict(self.telemetry),
        }

    def identity_subset(self) -> dict[str, Any]:
        """Fields that affect package identity / config_hash."""
        d = self.to_dict()
        return {
            "route": d["route"],
            "parse": {
                "stages": d["parse"]["stages"],
                "models": d["parse"]["models"],
                "doc_role": d["parse"]["doc_role"],
                "heading_threshold": d["parse"]["heading_threshold"],
                "heading_ambiguous_low": d["parse"]["heading_ambiguous_low"],
                "orphan_confidence": d["parse"]["orphan_confidence"],
                "orphan_salvage": d["parse"]["orphan_salvage"],
                "orphan_salvage_min_chars": d["parse"]["orphan_salvage_min_chars"],
                "slot_min_confidence": d["parse"]["slot_min_confidence"],
                "slot_fuzzy": d["parse"]["slot_fuzzy"],
                "max_clause_chars": d["parse"]["max_clause_chars"],
                "units_budget": d["parse"]["units_budget"],
                "chars_per_token": d["parse"]["chars_per_token"],
            },
            "models": {
                "aliases": d["models"]["aliases"],
                "tasks": d["models"]["tasks"],
            },
        }


class ConfigError(RejectError):
    def __init__(self, reason: ReasonCode, message: str) -> None:
        super().__init__(reason, message)


def normalize_doc_role(value: str | None) -> str:
    """Return a whitelisted doc_role or raise ConfigError."""
    role = DEFAULT_DOC_ROLE if value is None or value == "" else str(value).strip()
    if role not in DOC_ROLES:
        raise ConfigError(
            ReasonCode.CONFIG_INVALID,
            f"parse.doc_role must be one of {sorted(DOC_ROLES)}; got {role!r}",
        )
    return role


def normalize_pdf_geometry(value: Any) -> str:
    """Normalize route.pdf_geometry to auto|on|off."""
    if value is None or value == "":
        return DEFAULT_PDF_GEOMETRY
    text = str(value).strip().lower()
    if text in PDF_GEOMETRY_MODES:
        return text
    raise ConfigError(
        ReasonCode.CONFIG_INVALID,
        f"route.pdf_geometry must be one of {sorted(PDF_GEOMETRY_MODES)}; got {value!r}",
    )


def normalize_models_mode(value: Any) -> ModelsMode:
    """Normalize parse.models to off|auto|on (accepts legacy bools).

    Callers must use this helper (or ``models_mode()``); never rely on
    truthiness of ``ParseSettings.models`` — ``bool("off")`` is True.
    """
    if isinstance(value, bool):
        return "on" if value else "off"
    if value is None or value == "":
        return DEFAULT_MODELS_MODE
    text = str(value).strip().lower()
    if text in {"true", "1", "yes"}:
        return "on"
    if text in {"false", "0", "no"}:
        return "off"
    if text in MODELS_MODES:
        return text  # type: ignore[return-value]
    raise ConfigError(
        ReasonCode.CONFIG_INVALID,
        f"parse.models must be one of {sorted(MODELS_MODES)} (or bool); got {value!r}",
    )


def _config_schema_path() -> Path:
    candidates = [
        Path(__file__).resolve().parents[2] / "schemas" / "config.schema.json",
        Path(__file__).resolve().parent / "schemas" / "config.schema.json",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError("config.schema.json not found")


def _deep_merge(base: dict[str, Any], overlay: dict[str, Any], path: str = "") -> dict[str, Any]:
    """Deep-merge dicts; lists replaced; unknown keys raise."""
    out = copy.deepcopy(base)
    for key, value in overlay.items():
        here = f"{path}.{key}" if path else key
        if key not in out:
            # Allow adding nested provider/alias/task keys under known containers.
            if path.endswith((".providers", ".aliases", ".tasks")):
                out[key] = copy.deepcopy(value)
                continue
            raise ConfigError(ReasonCode.CONFIG_UNKNOWN_KEY, f"unknown config key: {here}")
        if isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = _deep_merge(out[key], value, here)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _parse_set_overrides(sets: list[str] | None) -> dict[str, Any]:
    """Parse CLI --set section.key=value into nested dict."""
    root: dict[str, Any] = {}
    for item in sets or []:
        if "=" not in item:
            raise ConfigError(ReasonCode.CONFIG_INVALID, f"--set expects key=value, got {item!r}")
        key, raw = item.split("=", 1)
        parts = key.split(".")
        cur: dict[str, Any] = root
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
            if not isinstance(cur, dict):
                raise ConfigError(ReasonCode.CONFIG_INVALID, f"invalid --set path {key}")
        cur[parts[-1]] = _coerce_scalar(raw)
    return root


def _coerce_scalar(raw: str) -> Any:
    lower = raw.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower == "null" or lower == "none":
        return None
    try:
        if "." in raw:
            return float(raw)
        return int(raw)
    except ValueError:
        return raw


def _env_overrides() -> dict[str, Any]:
    """CONTRACTPACK_<SECTION>__<KEY> → nested dict (best-effort flat keys)."""
    prefix = "CONTRACTPACK_"
    root: dict[str, Any] = {}
    for name, value in os.environ.items():
        if not name.startswith(prefix) or name == "CONTRACTPACK_PROFILE":
            continue
        body = name[len(prefix) :].lower()
        parts = body.split("__")
        if len(parts) < 2:
            continue
        cur: dict[str, Any] = root
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = _coerce_scalar(value)
    return root


def _load_toml(path: Path) -> dict[str, Any]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ConfigError(ReasonCode.CONFIG_INVALID, f"config root must be a table: {path}")
    return data


def _validate_schema(data: dict[str, Any]) -> None:
    import json

    schema = json.loads(_config_schema_path().read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.path))
    if errors:
        e = errors[0]
        path = ".".join(str(p) for p in e.path) or "<root>"
        raise ConfigError(ReasonCode.CONFIG_INVALID, f"{path}: {e.message}")


def _validate_refs(data: dict[str, Any]) -> None:
    models = data.get("models") or {}
    aliases = models.get("aliases") or {}
    providers = models.get("providers") or {}
    tasks = models.get("tasks") or {}

    for alias_name, alias in aliases.items():
        prov = alias.get("provider")
        if prov not in providers:
            raise ConfigError(
                ReasonCode.CONFIG_INVALID,
                f"models.aliases.{alias_name}.provider: unknown provider {prov!r}",
            )

    for task_id, override in tasks.items():
        if task_id not in KNOWN_TASK_IDS:
            raise ConfigError(
                ReasonCode.CONFIG_INVALID,
                f"models.tasks.{task_id}: not in task whitelist",
            )
        for field_name in ("model", "escalate_to"):
            alias = override.get(field_name)
            if alias and alias not in aliases:
                raise ConfigError(
                    ReasonCode.CONFIG_INVALID,
                    f"models.tasks.{task_id}.{field_name}: unknown alias {alias!r}",
                )
        bmax = override.get("batch_max")
        if bmax is not None and bmax > 8:
            raise ConfigError(
                ReasonCode.CONFIG_INVALID,
                f"models.tasks.{task_id}.batch_max: must be <= 8",
            )


def _to_config(data: dict[str, Any]) -> Config:
    eng = data.get("engine") or {}
    route = data.get("route") or {}
    parse = data.get("parse") or {}
    models = data.get("models") or {}
    cache = data.get("cache") or {}
    tel = data.get("telemetry") or {}

    providers = {
        k: ProviderSettings(**v) for k, v in (models.get("providers") or {}).items()
    }
    aliases = {k: AliasSettings(**v) for k, v in (models.get("aliases") or {}).items()}
    tasks = {k: TaskOverride(**v) for k, v in (models.get("tasks") or {}).items()}

    route_data = dict(route)
    route_data["pdf_geometry"] = normalize_pdf_geometry(route_data.get("pdf_geometry"))

    return Config(
        engine=EngineSettings(**eng),
        route=RouteSettings(**route_data),
        parse=ParseSettings(
            stages=tuple(parse.get("stages") or ("S0", "S1", "S2", "S3", "S4", "S5", "S6")),
            models=normalize_models_mode(parse.get("models", DEFAULT_MODELS_MODE)),
            doc_role=normalize_doc_role(parse.get("doc_role", DEFAULT_DOC_ROLE)),
            heading_threshold=float(parse.get("heading_threshold", 0.60)),
            heading_ambiguous_low=float(parse.get("heading_ambiguous_low", 0.35)),
            orphan_confidence=float(parse.get("orphan_confidence", 0.60)),
            orphan_salvage=bool(parse.get("orphan_salvage", True)),
            orphan_salvage_min_chars=int(parse.get("orphan_salvage_min_chars", 20)),
            slot_min_confidence=float(parse.get("slot_min_confidence", 0.60)),
            slot_fuzzy=float(parse.get("slot_fuzzy", 0.95)),
            max_clause_chars=int(parse.get("max_clause_chars", 8000)),
            units_budget=int(parse.get("units_budget", 2400)),
            chars_per_token=float(parse.get("chars_per_token", 1.6)),
        ),
        models=ModelsSettings(
            gpu_concurrency=int(models.get("gpu_concurrency", 8)),
            doc_concurrency=int(models.get("doc_concurrency", 2)),
            timeout_s=float(models.get("timeout_s", 60.0)),
            providers=providers,
            aliases=aliases,
            tasks=tasks,
        ),
        cache=CacheSettings(**cache),
        telemetry=TelemetrySettings(**tel),
    )


def load_config(
    path: str | Path | None = None,
    *,
    profile: str | None = None,
    sets: list[str] | None = None,
    no_model: bool | None = None,
) -> Config:
    """Load defaults ← file ← profile ← env ← --set ← --no-model."""
    merged: dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)

    cfg_path: Path | None = None
    if path is not None:
        cfg_path = Path(path)
    elif Path("contractpack.toml").is_file():
        cfg_path = Path("contractpack.toml")

    if cfg_path is not None:
        if not cfg_path.is_file():
            raise ConfigError(ReasonCode.CONFIG_INVALID, f"config file not found: {cfg_path}")
        merged = _deep_merge(merged, _load_toml(cfg_path))

    prof = profile or os.environ.get("CONTRACTPACK_PROFILE")
    if prof:
        candidates = []
        if cfg_path is not None:
            candidates.append(cfg_path.parent / f"contractpack.{prof}.toml")
        candidates.append(Path(".") / f"contractpack.{prof}.toml")
        # Repo-root fallback when invoked from another cwd (editable install).
        candidates.append(Path(__file__).resolve().parents[2] / f"contractpack.{prof}.toml")
        prof_path = next((p for p in candidates if p.is_file()), None)
        if prof_path is None:
            raise ConfigError(
                ReasonCode.CONFIG_INVALID,
                f"profile not found: contractpack.{prof}.toml (searched {[str(p) for p in candidates]})",
            )
        merged = _deep_merge(merged, _load_toml(prof_path))

    env_overlay = _env_overrides()
    if env_overlay:
        merged = _deep_merge(merged, env_overlay)

    set_overlay = _parse_set_overrides(sets)
    if set_overlay:
        merged = _deep_merge(merged, set_overlay)

    if no_model is True:
        merged.setdefault("parse", {})["models"] = "off"

    # --set route.ocr_engine=none is coerced to Python None by _coerce_scalar;
    # restore the string enum so schema validation succeeds.
    route_merged = merged.setdefault("route", {})
    if route_merged.get("ocr_engine") is None:
        route_merged["ocr_engine"] = "none"

    # Normalize parse.models before schema (accepts legacy bool / true|false strings).
    parse_merged = merged.setdefault("parse", {})
    parse_merged["models"] = normalize_models_mode(
        parse_merged.get("models", DEFAULT_MODELS_MODE)
    )

    _validate_schema(merged)
    _validate_refs(merged)
    return _to_config(merged)


def identity_fingerprint(cfg: Config) -> str:
    payload = cfg.identity_subset()
    return "sha256:" + sha256_hex(canonical_dumps(payload).encode("utf-8"))


def redact_config_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Redact secret-bearing fields for display."""
    out = copy.deepcopy(data)
    providers = ((out.get("models") or {}).get("providers") or {})
    for prov in providers.values():
        if not isinstance(prov, dict):
            continue
        if prov.get("api_key"):
            prov["api_key"] = "***"
    return out


def inject_provider_api_keys(cfg: Config, keys: dict[str, str] | None) -> Config:
    """Return a new Config with inline provider ``api_key`` values (immutable)."""
    if not keys:
        return cfg
    providers = dict(cfg.models.providers)
    changed = False
    for name, key in keys.items():
        text = str(key or "").strip()
        if not text or name not in providers:
            continue
        providers[name] = replace(providers[name], api_key=text)
        changed = True
    if not changed:
        return cfg
    return replace(cfg, models=replace(cfg.models, providers=providers))
