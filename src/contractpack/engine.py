"""Engine facade: parse → package → verify → trace/replay."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from contractpack.anchors.pdf_geometry import should_enrich_pdf_geometry
from contractpack.anchors.quote import ANCHOR_VER
from contractpack.artifacts import load_package, package_diff, write_run_artifacts
from contractpack.config import (
    Config,
    EngineSettings,
    identity_fingerprint,
    inject_provider_api_keys,
    load_config,
)
from contractpack.errors import ReasonCode, RejectError, VerifyError
from contractpack.hashing import package_hash, package_id_from_hash
from contractpack.models.factory import build_gateway
from contractpack.models.types import (
    EXTRACT_VER_S4,
    RELATIONS_VER_S5,
    STRUCTURE_VER_S3,
    UNITS_VER_S6,
    ParsedDocument,
    RoutePlan,
    versions_w1,
)
from contractpack.models_mode import models_allowed, models_mode
from contractpack.package_builder import build_package
from contractpack.rules.loader import resolve_rules
from contractpack.s0_ingest import ingest
from contractpack.s1_route import build_route, probe_bytes
from contractpack.s2_parse import parse_document
from contractpack.s3_escalate import needs_model_escalation
from contractpack.s3_structure import structure_blocks
from contractpack.s4_extract import extract_slots
from contractpack.s5_relations import relate
from contractpack.s6_units import build_units
from contractpack.schema_util import validate_package
from contractpack.observe.events import ProgressSink, emit_safe, make_event
from contractpack.tasks.cache import build_cache
from contractpack.tasks.executor import TaskExecutor
from contractpack.tasks.prompts import PromptRegistry
from contractpack.tasks.registry import get_default_registry
from contractpack.tasks.telemetry import TelemetryRecorder


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _new_run_id() -> str:
    return "run_" + uuid.uuid4().hex[:16]


_KNOWN_FORMATS = {
    "docx",
    "pdf",
    "txt",
    "md",
    "markdown",
    "html",
    "htm",
    "rtf",
    "doc",
    "ofd",
    "png",
    "jpg",
    "jpeg",
    "tif",
    "tiff",
}


def _detect_format(suffix: str, adapter_head: str) -> str:
    if suffix == "markdown":
        return "md"
    if suffix == "htm":
        return "html"
    if suffix in _KNOWN_FORMATS:
        return suffix
    if "docx" in adapter_head:
        return "docx"
    if "doc_legacy" in adapter_head or adapter_head == "doc_ole":
        return "doc"
    if "ofd" in adapter_head:
        return "ofd"
    if "image" in adapter_head:
        return "png"
    if "html" in adapter_head:
        return "html"
    if "rtf" in adapter_head:
        return "rtf"
    if "plain" in adapter_head:
        return "txt"
    return "pdf"


@dataclass
class EngineConfig:
    """0.1.0-compatible thin config (still supported)."""

    max_bytes: int = 200 * 1024 * 1024
    versions: dict[str, Any] = field(default_factory=versions_w1)


class Engine:
    def __init__(
        self,
        config: EngineConfig | Config | None = None,
        *,
        settings: Config | None = None,
        gateway: Any | None = None,
        trace_dir: Path | None = None,
        progress: ProgressSink | None = None,
    ) -> None:
        if isinstance(config, Config):
            self.settings = config
            self.config = EngineConfig(max_bytes=config.engine.max_bytes, versions=versions_w1())
        elif isinstance(config, EngineConfig):
            self.config = config
            base = settings or load_config(no_model=True)
            self.settings = replace(
                base,
                engine=EngineSettings(
                    max_bytes=config.max_bytes,
                    fail_fast=base.engine.fail_fast,
                ),
            )
        else:
            self.config = EngineConfig()
            self.settings = settings or load_config(no_model=True)

        self.progress = progress
        self.registry = get_default_registry().apply_config(self.settings)
        self.prompts = PromptRegistry()
        self.rules = resolve_rules(
            self.settings.parse.doc_role,
            self.settings.route.rules_ver,
        )
        self.cache = build_cache(
            enabled=self.settings.cache.enabled,
            backend=self.settings.cache.backend,
            dir_path=self.settings.cache.dir,
        )
        # When writing a run trace dir, always keep prompt/response for observe UI.
        store_prompts = self.settings.telemetry.store_prompts or (trace_dir is not None)
        store_responses = self.settings.telemetry.store_responses or (trace_dir is not None)
        self.telemetry = TelemetryRecorder(
            log_jsonl=self.settings.telemetry.log_jsonl,
            redact_pii=self.settings.telemetry.redact_pii,
            store_prompts=store_prompts,
            store_responses=store_responses,
            trace_dir=trace_dir,
            progress=progress,
        )
        self.gateway = gateway
        self._ocr_provider = None
        self.executor: TaskExecutor | None = None
        # Eager executor only for forced-on; auto prepares lazily on escalate.
        if models_mode(self.settings) == "on":
            self._ensure_executor()

    def _ensure_executor(self) -> TaskExecutor:
        """Build TaskExecutor once (prompts + gateway)."""
        if self.executor is not None:
            return self.executor
        if self.gateway is None:
            self.gateway = build_gateway(self.settings)
        self.registry.require_prompts()
        self.executor = TaskExecutor(
            config=self.settings,
            registry=self.registry,
            gateway=self.gateway,
            prompts=self.prompts,
            cache=self.cache,
            telemetry=self.telemetry,
            chars_per_token=self.settings.parse.chars_per_token,
            progress=self.progress,
        )
        return self.executor

    @classmethod
    def from_config(
        cls,
        path: str | Path | None = None,
        *,
        profile: str | None = None,
        sets: list[str] | None = None,
        no_model: bool | None = None,
        provider_api_keys: dict[str, str] | None = None,
        gateway: Any | None = None,
        trace_dir: Path | None = None,
        progress: ProgressSink | None = None,
    ) -> Engine:
        cfg = load_config(path, profile=profile, sets=sets, no_model=no_model)
        cfg = inject_provider_api_keys(cfg, provider_api_keys)
        return cls(cfg, gateway=gateway, trace_dir=trace_dir, progress=progress)

    def _emit(self, type: str, *, run_id: str | None = None, stage: str | None = None, **data: Any) -> None:
        emit_safe(self.progress, make_event(type, run_id=run_id, stage=stage, **data))

    def route(self, path: str | Path, *, explain: bool = True) -> RoutePlan:
        ing = ingest(path, max_bytes=self.settings.engine.max_bytes)
        probe = probe_bytes(ing, chars_per_page=self.settings.route.chars_per_page)
        plan = build_route(ing, probe, route_settings=self.settings.route)
        if not explain:
            plan.explain = []
        return plan

    def parse(self, path: str | Path, *, run_id: str | None = None) -> ParsedDocument:
        from contractpack.s2_parse.ocr.registry import resolve_ocr_provider

        run_id = run_id or _new_run_id()
        source = str(Path(path).name)
        self._emit("stage_started", run_id=run_id, stage="S0", source=source)
        ing = ingest(path, max_bytes=self.settings.engine.max_bytes)
        self._emit(
            "stage_finished",
            run_id=run_id,
            stage="S0",
            doc_id=ing.doc_id,
            bytes=len(ing.blob),
        )

        self._emit("stage_started", run_id=run_id, stage="S1", source=source)
        probe = probe_bytes(ing, chars_per_page=self.settings.route.chars_per_page)
        route = build_route(ing, probe, route_settings=self.settings.route)
        self._emit(
            "stage_finished",
            run_id=run_id,
            stage="S1",
            tier=route.tier,
            adapter_chain=list(route.adapter_chain),
        )

        self._emit("stage_started", run_id=run_id, stage="S2", source=source)
        ocr_provider = self._ocr_provider or resolve_ocr_provider(
            self.settings.route.ocr_engine
        )
        pages, blocks, ocr_ver, parse_warnings = parse_document(
            ing.blob,
            route,
            chars_per_page=self.settings.route.chars_per_page,
            ocr_provider=ocr_provider,
            ocr_lang=self.settings.route.ocr_lang,
            ocr_dpi=self.settings.route.ocr_dpi,
            ocr_engine=self.settings.route.ocr_engine,
        )
        geo_warnings: list[str] = []
        geometry_ran = False
        if should_enrich_pdf_geometry(self.settings.route.pdf_geometry):
            from contractpack.anchors.pdf_geometry import enrich_blocks_with_pdf_bbox

            # Enrich-only: never replaces extracted text / char spans.
            if (ing.suffix or "").lower() == ".pdf" or (
                route.adapter_chain and route.adapter_chain[0] in {"pdf_text", "pdf_render"}
            ):
                blocks, geo_warnings = enrich_blocks_with_pdf_bbox(ing.blob, blocks)
                geometry_ran = True
        self._emit(
            "stage_finished",
            run_id=run_id,
            stage="S2",
            pages=len(pages),
            blocks=len(blocks),
            ocr=ocr_ver,
        )
        self._emit(
            "counts",
            run_id=run_id,
            stage="S2",
            pages=len(pages),
            blocks=len(blocks),
        )

        fmt = _detect_format(ing.suffix, route.adapter_chain[0] if route.adapter_chain else "")

        versions = dict(self.config.versions)
        versions["ocr"] = ocr_ver
        versions["doc_role"] = self.settings.parse.doc_role
        versions["rules"] = self.rules.rules_ver
        mode = models_mode(self.settings)
        allowed = models_allowed(self.settings, gateway=self.gateway)
        # Package marks models_enabled when model path actually ran (on, or auto escalate).
        models_used = mode == "on"
        config_hash = None

        stages = set(self.settings.parse.stages)
        clauses = []
        tables = []
        warnings: list[str] = list(parse_warnings) + list(geo_warnings)
        if any(p.reason_code == "ocr_not_executed" for p in pages):
            if "ocr_not_executed" not in warnings:
                warnings.append("ocr_not_executed")
        # Include route-planned OCR signals for escalation policy.
        for w in route.expected_warnings or []:
            if w not in warnings:
                warnings.append(w)
        if geometry_ran or "S3" in stages:
            versions["anchor"] = ANCHOR_VER
        if "S3" in stages:
            versions["structure"] = STRUCTURE_VER_S3
            if mode == "on":
                executor = self._ensure_executor()
                self._emit("stage_started", run_id=run_id, stage="S3", models=True, mode=mode)
                structured = structure_blocks(
                    blocks,
                    rules=self.rules,
                    parse=self.settings.parse,
                    executor=executor,
                )
            else:
                # Rules-first (off and auto).
                self._emit("stage_started", run_id=run_id, stage="S3", models=False, mode=mode)
                structured = structure_blocks(
                    blocks,
                    rules=self.rules,
                    parse=self.settings.parse,
                    executor=None,
                )
                if mode == "auto" and allowed:
                    need, reasons = needs_model_escalation(
                        stats=structured.stats,
                        route=route,
                        warnings=list(warnings) + list(structured.warnings),
                    )
                    if need:
                        self._emit(
                            "model_escalation",
                            run_id=run_id,
                            stage="S3",
                            reasons=reasons,
                            stats=dict(structured.stats),
                        )
                        try:
                            executor = self._ensure_executor()
                            structured = structure_blocks(
                                blocks,
                                rules=self.rules,
                                parse=self.settings.parse,
                                executor=executor,
                            )
                            models_used = True
                            warnings = list(warnings) + [
                                f"model_escalated:{','.join(reasons)}"
                            ]
                        except Exception as exc:  # keep rules-only tree
                            warnings = list(warnings) + [
                                f"model_escalate_failed:{type(exc).__name__}"
                            ]
                            self._emit(
                                "model_escalation_failed",
                                run_id=run_id,
                                stage="S3",
                                reasons=reasons,
                                error=str(exc),
                                error_type=type(exc).__name__,
                            )

            clauses = structured.clauses
            tables = structured.tables
            warnings = list(warnings) + list(structured.warnings)
            self._emit(
                "stage_finished",
                run_id=run_id,
                stage="S3",
                clauses=len(clauses),
                tables=len(tables),
                models=models_used,
                escalated=models_used and mode == "auto",
            )
            self._emit(
                "counts",
                run_id=run_id,
                stage="S3",
                pages=len(pages),
                blocks=len(blocks),
                clauses=len(clauses),
                tables=len(tables),
            )

        # Only stamp model identity onto the package when models actually ran,
        # so rules-only auto ≈ --no-model for package_hash.
        if models_used:
            versions["models_mode"] = mode
            versions["config"] = self.settings.config_schema_ver
            config_hash = identity_fingerprint(self.settings)

        return ParsedDocument(
            blob=ing.blob,
            source=str(ing.path.name),
            doc_id=ing.doc_id,
            input_sha256=ing.sha256,
            format=fmt,
            probe=probe,
            route=route,
            pages=pages,
            blocks=blocks,
            run_id=run_id,
            started_at=_now_iso(),
            versions=versions,
            config_hash=config_hash,
            models_enabled=models_used,
            model_runs=[],
            clauses=clauses,
            tables=tables,
            warnings=warnings,
            doc_role=self.settings.parse.doc_role,
        )

    def package(self, parsed: ParsedDocument, *, units: bool = False) -> dict[str, Any]:
        stages = set(self.settings.parse.stages)
        models_enabled = bool(parsed.models_enabled)
        want_units = units or ("S6" in stages)
        run_id = parsed.run_id

        if "S4" in stages and (parsed.clauses or parsed.blocks):
            self._emit(
                "stage_started",
                run_id=run_id,
                stage="S4",
                clauses=len(parsed.clauses),
                models=models_enabled,
            )
            parsed.versions = dict(parsed.versions)
            parsed.versions["extract"] = EXTRACT_VER_S4
            extracted = extract_slots(
                parsed.clauses,
                rules=self.rules,
                parse=self.settings.parse,
                executor=self.executor if models_enabled else None,
                blocks=parsed.blocks,
            )
            parsed.slots = extracted.slots
            parsed.warnings = list(parsed.warnings) + list(extracted.warnings)
            self._emit(
                "stage_finished",
                run_id=run_id,
                stage="S4",
                slots=len(parsed.slots),
            )
            self._emit(
                "counts",
                run_id=run_id,
                stage="S4",
                clauses=len(parsed.clauses),
                slots=len(parsed.slots),
            )

        if "S5" in stages and parsed.clauses:
            self._emit(
                "stage_started",
                run_id=run_id,
                stage="S5",
                clauses=len(parsed.clauses),
                models=models_enabled,
            )
            parsed.versions = dict(parsed.versions)
            parsed.versions["relations"] = RELATIONS_VER_S5
            related = relate(
                parsed.clauses,
                rules=self.rules,
                executor=self.executor if models_enabled else None,
            )
            parsed.edges = related.edges
            parsed.warnings = list(parsed.warnings) + list(related.warnings)
            if related.unresolved_refs:
                parsed.warnings.append(f"unresolved_refs:{related.unresolved_refs}")
            self._emit(
                "stage_finished",
                run_id=run_id,
                stage="S5",
                relations=len(parsed.edges),
                unresolved_refs=related.unresolved_refs,
            )
            self._emit(
                "counts",
                run_id=run_id,
                stage="S5",
                clauses=len(parsed.clauses),
                slots=len(parsed.slots),
                relations=len(parsed.edges),
            )

        if want_units and parsed.clauses:
            self._emit(
                "stage_started",
                run_id=run_id,
                stage="S6",
                clauses=len(parsed.clauses),
            )
            parsed.versions = dict(parsed.versions)
            parsed.versions["units"] = UNITS_VER_S6
            built = build_units(
                parsed.clauses,
                parsed.edges,
                budget=self.settings.parse.units_budget,
                chars_per_token=self.settings.parse.chars_per_token,
            )
            parsed.units = built.units
            parsed.warnings = list(parsed.warnings) + list(built.warnings)
            self._emit(
                "stage_finished",
                run_id=run_id,
                stage="S6",
                units=len(parsed.units),
            )
            self._emit(
                "counts",
                run_id=run_id,
                stage="S6",
                clauses=len(parsed.clauses),
                slots=len(parsed.slots),
                relations=len(parsed.edges),
                units=len(parsed.units),
            )

        if parsed.models_enabled:
            parsed.model_runs = self.telemetry.package_runs()
        return build_package(parsed)

    def verify(self, pkg: dict[str, Any] | str | Path) -> dict[str, Any]:
        if not isinstance(pkg, dict):
            path = Path(pkg)
            if path.is_dir():
                path = path / "contract-package.json"
            pkg = json.loads(path.read_text(encoding="utf-8"))

        errors = validate_package(pkg)
        if errors:
            raise VerifyError(
                ReasonCode.SCHEMA_INVALID,
                "schema validation failed: " + "; ".join(errors[:8]),
            )

        expected_hash = package_hash(pkg)
        actual = pkg.get("package_hash")
        if actual is not None and actual != expected_hash:
            raise VerifyError(
                ReasonCode.HASH_MISMATCH,
                f"package_hash mismatch: got {actual}, expected {expected_hash}",
            )

        expected_id = package_id_from_hash(expected_hash)
        actual_id = pkg.get("package_id")
        if actual_id is not None and actual_id != expected_id:
            raise VerifyError(
                ReasonCode.HASH_MISMATCH,
                f"package_id mismatch: got {actual_id}, expected {expected_id}",
            )

        ledger = pkg.get("ledger") or {}
        failed = set(ledger.get("failed_pages") or [])
        page_map = (pkg.get("document") or {}).get("page_map") or []
        page_failed = {p["page"] for p in page_map if p.get("status") == "failed"}
        if failed != page_failed:
            raise VerifyError(
                ReasonCode.LEDGER_INCONSISTENT,
                f"ledger.failed_pages {sorted(failed)} != page_map failed {sorted(page_failed)}",
            )

        return {
            "ok": True,
            "package_id": expected_id,
            "package_hash": expected_hash,
        }

    def trace(
        self,
        pkg: dict[str, Any] | str | Path,
        *,
        clause_key: str,
    ) -> dict[str, Any]:
        if not isinstance(pkg, dict):
            path = Path(pkg)
            if path.is_dir():
                path = path / "contract-package.json"
            pkg = json.loads(path.read_text(encoding="utf-8"))

        clause = next((c for c in (pkg.get("clauses") or []) if c.get("key") == clause_key), None)
        if clause is None:
            raise RejectError(ReasonCode.CONFIG_INVALID, f"clause not found: {clause_key}")

        spans = clause.get("spans") or []
        block_hits: list[dict[str, Any]] = []
        for block in pkg.get("blocks") or []:
            bspan = block.get("char_span")
            if not bspan:
                continue
            for sp in spans:
                cspan = sp.get("char") or []
                if sp.get("page") != block.get("page"):
                    continue
                # Overlap between clause span and block char_span.
                if (
                    len(cspan) == 2
                    and len(bspan) == 2
                    and cspan[0] < bspan[1]
                    and bspan[0] < cspan[1]
                ):
                    block_hits.append(
                        {
                            "block_id": block.get("id"),
                            "page": block.get("page"),
                            "bbox": block.get("bbox"),
                            "char_span": bspan,
                            "text": block.get("text"),
                        }
                    )
                    break

        slots = [s for s in (pkg.get("slots") or []) if s.get("clause") == clause_key]
        relations = [
            r
            for r in (pkg.get("relations") or [])
            if r.get("from") == clause_key or r.get("to") == clause_key
        ]
        return {
            "clause_key": clause_key,
            "clause": clause,
            "spans": spans,
            "blocks": block_hits,
            "slots": slots,
            "relations": relations,
            "traceable": bool(spans),
            "chain": [
                "clause",
                "span",
                "block",
                "page",
                "bbox",
                "artifact",
                "source_file",
            ],
        }

    def replay(
        self,
        run_dir: str | Path,
        *,
        from_stage: str = "S0",
        mode: str = "cache",
        source_path: str | Path | None = None,
        out_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        """Replay a previous run directory.

        - cache: reload package artifacts and assert hash stability
        - rerun: re-parse source (must be provided) and diff against original
        """
        if from_stage != "S0":
            raise RejectError(
                ReasonCode.NOT_IMPLEMENTED,
                f"stage-selective replay from {from_stage} not implemented; use --from S0",
            )
        run_path = Path(run_dir)
        original = load_package(run_path)
        original_hash = original.get("package_hash")

        if mode == "cache":
            # Re-verify from on-disk package (byte-stable content hash).
            self.verify(original)
            return {
                "ok": True,
                "mode": "cache",
                "run_id": original.get("run", {}).get("run_id"),
                "package_id": original.get("package_id"),
                "package_hash": original_hash,
                "equal": True,
            }

        if mode != "rerun":
            raise RejectError(ReasonCode.CONFIG_INVALID, f"unknown replay mode: {mode}")

        resolved_source = Path(source_path) if source_path else None
        if resolved_source is None:
            manifest_path = run_path / "run-manifest.json"
            if manifest_path.is_file():
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                hint = manifest.get("source_path")
                if hint:
                    resolved_source = Path(hint)
        if resolved_source is None or not resolved_source.is_file():
            raise RejectError(
                ReasonCode.CONFIG_INVALID,
                "rerun mode requires --source (or run-manifest.json source_path) to an existing file",
            )

        # Reuse this Engine (config/profile/models) instead of a fresh default.
        dest_dir = Path(out_dir or (run_path / "replay_rerun"))
        dest_dir.mkdir(parents=True, exist_ok=True)
        parsed = self.parse(resolved_source)
        new_pkg = self.package(parsed, units=True)
        new_pkg = dict(new_pkg)
        new_pkg.setdefault("run", {})
        # Annotate lineage without affecting content hash (run_id/replay_of are volatile).
        new_pkg["run"]["replay_of"] = original.get("run", {}).get("run_id")
        ph = package_hash(new_pkg)
        new_pkg["package_hash"] = ph
        new_pkg["package_id"] = package_id_from_hash(ph)
        self.verify(new_pkg)

        (dest_dir / "contract-package.json").write_text(
            json.dumps(new_pkg, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        manifest = {
            "run_id": new_pkg["run"]["run_id"],
            "package_id": new_pkg["package_id"],
            "package_hash": new_pkg.get("package_hash"),
            "source": new_pkg["document"]["source"],
            "source_path": str(resolved_source.resolve()),
            "pipeline": new_pkg["run"]["pipeline"],
            "config_hash": new_pkg["run"].get("config_hash"),
            "input_sha256": new_pkg["run"].get("input_sha256"),
            "replay_of": new_pkg["run"].get("replay_of"),
            "mode": "rerun",
        }
        (dest_dir / "run-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        write_run_artifacts(dest_dir, new_pkg)

        return {
            "ok": True,
            "mode": "rerun",
            "replay_of": original.get("run", {}).get("run_id"),
            "run_id": new_pkg["run"]["run_id"],
            "package_hash": new_pkg["package_hash"],
            "diff": package_diff(original, new_pkg),
        }


def run_to_dir(
    path: str | Path,
    out_dir: str | Path,
    *,
    units: bool = False,
    config: str | Path | None = None,
    profile: str | None = None,
    sets: list[str] | None = None,
    no_model: bool | None = None,
    provider_api_keys: dict[str, str] | None = None,
    progress: ProgressSink | None = None,
    record_history: bool = True,
) -> dict[str, Any]:
    """Parse + package + write contract-package.json and trace artifacts under out_dir.

    ``no_model=None`` keeps config/profile defaults; pass ``True`` to force rules-only.
    Always writes ``out/trace/events.jsonl``; optional ``progress`` is fan-out alongside it.
    When ``record_history`` is true, appends a row to the workspace SQLite history DB.
    ``provider_api_keys`` injects inline provider secrets without touching process env.
    """
    from contractpack.observe.events import FanoutSink, JsonlSink

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    events_path = out / "trace" / "events.jsonl"
    sinks: list[ProgressSink] = [JsonlSink(events_path, truncate=True)]
    if progress is not None:
        sinks.append(progress)
    sink: ProgressSink = sinks[0] if len(sinks) == 1 else FanoutSink(sinks)

    eng = Engine.from_config(
        config,
        profile=profile,
        sets=sets,
        no_model=no_model,
        provider_api_keys=provider_api_keys,
        trace_dir=out / "trace",
        progress=sink,
    )
    source = str(Path(path).resolve())
    run_id = _new_run_id()
    history = None
    history_id = None
    if record_history:
        from contractpack.observe.history import RunHistoryStore, default_history_path

        history = RunHistoryStore(default_history_path(out))
        hist_root = default_history_path(out).parent
        try:
            out_rel = str(out.resolve().relative_to(hist_root.resolve()))
        except ValueError:
            out_rel = out.name
        history_id = history.start(
            source_name=Path(path).name,
            source_path=source,
            out_root=str(out.resolve()),
            out_rel=out_rel,
            profile=profile,
            # Provisional; finish() overwrites with parsed.models_enabled (actual use).
            models_enabled=False,
        )
    emit_safe(
        sink,
        make_event(
            "run_started",
            run_id=run_id,
            source=source,
            out=str(out),
            units=units,
            models=False,
            models_mode=models_mode(eng.settings),
            models_allowed=models_allowed(eng.settings, gateway=eng.gateway),
            profile=profile,
        ),
    )
    try:
        parsed = eng.parse(path, run_id=run_id)
        pkg = eng.package(parsed, units=units)
        eng.verify(pkg)

        dest = out / "contract-package.json"
        dest.write_text(json.dumps(pkg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        manifest = {
            "run_id": pkg["run"]["run_id"],
            "package_id": pkg["package_id"],
            "package_hash": pkg.get("package_hash"),
            "source": pkg["document"]["source"],
            "source_path": source,
            "pipeline": pkg["run"]["pipeline"],
            "config_hash": pkg["run"].get("config_hash"),
            "input_sha256": pkg["run"].get("input_sha256"),
        }
        (out / "run-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        write_run_artifacts(out, pkg)
        ledger = pkg.get("ledger") or {}
        emit_safe(
            sink,
            make_event(
                "run_finished",
                run_id=pkg["run"]["run_id"],
                package_id=pkg["package_id"],
                package_hash=pkg.get("package_hash"),
                tier=(pkg.get("document") or {}).get("quality", {}).get("tier"),
                pages=pkg.get("document", {}).get("pages"),
                blocks=len(pkg.get("blocks") or []),
                clauses=len(pkg.get("clauses") or []),
                slots=len(pkg.get("slots") or []),
                relations=len(pkg.get("relations") or []),
                units=len(pkg.get("units") or []),
                low_confidence=ledger.get("low_confidence"),
                failed_pages=ledger.get("failed_pages"),
                unresolved_refs=ledger.get("unresolved_refs"),
            ),
        )
        if history is not None and history_id is not None:
            run = pkg.get("run") or {}
            doc = pkg.get("document") or {}
            history.finish(
                history_id,
                status="done",
                package_id=pkg.get("package_id"),
                run_id=run.get("run_id"),
                pages=doc.get("pages"),
                clauses=len(pkg.get("clauses") or []),
                slots=len(pkg.get("slots") or []),
                units=len(pkg.get("units") or []),
                model_runs=len(run.get("model_runs") or []),
                models_enabled=bool(parsed.models_enabled),
            )
        return pkg
    except Exception as exc:
        emit_safe(
            sink,
            make_event(
                "run_failed",
                source=source,
                error=str(exc),
                error_type=type(exc).__name__,
            ),
        )
        if history is not None and history_id is not None:
            history.finish(history_id, status="error", error=str(exc))
        raise
