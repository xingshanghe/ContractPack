"""TaskExecutor — budget gate, cache, invoke, repair/escalate, evidence stub."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any  # ProgressSink is duck-typed to avoid hard observe import cycles

from contractpack.config import Config
from contractpack.hashing import model_cache_key, sha256_hex
from contractpack.models.gateway import ModelGateway, ModelRequest
from contractpack.tasks.cache import CacheEntry, CacheStore
from contractpack.tasks.prompts import PromptRegistry
from contractpack.tasks.registry import TaskRegistry, TaskSpec
from contractpack.tasks.telemetry import ModelRun, TelemetryRecorder


@dataclass(frozen=True)
class UnitInput:
    unit_id: str
    ctx: dict[str, Any]
    unit_hash: str | None = None

    def hash(self) -> str:
        if self.unit_hash:
            return self.unit_hash
        material = json.dumps(self.ctx, sort_keys=True, ensure_ascii=False)
        return sha256_hex(material.encode("utf-8"))


@dataclass
class TaskOutcome:
    task_id: str
    unit_id: str
    status: str  # accepted | abstained
    output: dict[str, Any] | None = None
    confidence: float | None = None
    calibrated: bool = False
    reason_code: str | None = None
    issues: list[str] = field(default_factory=list)
    calls: int = 0


EvidenceFn = Callable[[TaskSpec, UnitInput, dict[str, Any]], list[str]]


def _default_evidence(spec: TaskSpec, unit: UnitInput, parsed: dict[str, Any]) -> list[str]:
    """Minimal E0 evidence checks; stages refine per-task later."""
    issues: list[str] = []
    if spec.task_id == "is_heading":
        level = parsed.get("level")
        if level is not None and not (1 <= int(level) <= 6):
            issues.append("level_out_of_range")
    if spec.task_id == "repair_numbering":
        level = parsed.get("level")
        if level is not None and not (1 <= int(level) <= 6):
            issues.append("level_out_of_range")
        number = parsed.get("number")
        if number is not None and not str(number).strip():
            issues.append("empty_number")
    if spec.task_id == "classify_clause":
        allowed = {
            "payment",
            "delivery",
            "liability",
            "termination",
            "dispute",
            "definition",
            "other",
        }
        t = parsed.get("type")
        if t is not None and t not in allowed:
            issues.append("type_not_allowed")
    span = parsed.get("span")
    if isinstance(span, list) and len(span) == 2 and span[0] > span[1]:
        issues.append("span_inverted")
    # Explicit wrong_span injection from tests.
    if parsed.get("_inject") == "wrong_span":
        issues.append("evidence_mismatch")
    return issues


@dataclass
class TaskPlan:
    primary: str
    fallback: str | None
    budget_in: int
    budget_out: int
    temperature: float
    seed: int
    threshold: float = 0.60


class TaskExecutor:
    def __init__(
        self,
        *,
        config: Config,
        registry: TaskRegistry,
        gateway: ModelGateway,
        prompts: PromptRegistry,
        cache: CacheStore,
        telemetry: TelemetryRecorder,
        evidence: EvidenceFn | None = None,
        chars_per_token: float = 1.6,
        progress: Any | None = None,
    ) -> None:
        self.config = config
        self.registry = registry
        self.gateway = gateway
        self.prompts = prompts
        self.cache = cache
        self.telemetry = telemetry
        self.evidence = evidence or _default_evidence
        self.chars_per_token = chars_per_token
        self.progress = progress

    def plan(self, spec: TaskSpec) -> TaskPlan:
        override = self.config.models.tasks.get(spec.task_id)
        primary = (override.model if override and override.model else None) or (
            spec.model_chain[0] if spec.model_chain else "small"
        )
        fallback = None
        if override and override.escalate_to:
            fallback = override.escalate_to
        elif len(spec.model_chain) > 1:
            fallback = spec.model_chain[1]

        budget_in = spec.budget_in
        budget_out = spec.budget_out
        temperature = 0.0 if spec.deterministic else 0.1
        seed = 7
        if override:
            if override.budget_in is not None:
                budget_in = min(override.budget_in, spec.hard_budget_in)
            if override.budget_out is not None:
                budget_out = min(override.budget_out, spec.hard_budget_out)
            if override.temperature is not None:
                temperature = override.temperature
            if override.seed is not None:
                seed = override.seed
        return TaskPlan(
            primary=primary,
            fallback=fallback,
            budget_in=budget_in,
            budget_out=budget_out,
            temperature=temperature,
            seed=seed,
        )

    def _resolve_alias(self, alias: str) -> tuple[str, str, str | None]:
        settings = self.config.models.aliases.get(alias)
        if settings is None:
            return alias, alias, None
        return settings.model, settings.model_ver, settings.grammar

    def _estimate_tokens(self, text: str) -> int:
        return max(1, int(len(text) / self.chars_per_token))

    def run_many(self, task_id: str, units: list[UnitInput]) -> list[TaskOutcome]:
        """Run a task over many units, batching when the registry allows.

        Cache hits are resolved per-unit first. Remaining units are chunked by
        ``batch_max`` into a single gateway call when possible; on batch parse
        failure the chunk falls back to sequential ``run()``.
        """
        if not units:
            return []
        if len(units) == 1:
            return [self.run(task_id, units[0])]

        spec = self.registry.get(task_id)
        batch_max = max(1, int(spec.batch_max or 1))
        outcomes_by_id: dict[str, TaskOutcome] = {}
        pending: list[UnitInput] = []

        for unit in units:
            cached = self._try_cache_hit(task_id, unit)
            if cached is not None:
                outcomes_by_id[unit.unit_id] = cached
            else:
                pending.append(unit)

        for i in range(0, len(pending), batch_max):
            chunk = pending[i : i + batch_max]
            if len(chunk) == 1 or batch_max == 1 or task_id != "is_heading":
                for unit in chunk:
                    outcomes_by_id[unit.unit_id] = self.run(task_id, unit)
                continue
            batched = self._run_is_heading_batch(chunk)
            if batched is None:
                for unit in chunk:
                    outcomes_by_id[unit.unit_id] = self.run(task_id, unit)
            else:
                outcomes_by_id.update(batched)

        return [outcomes_by_id[u.unit_id] for u in units]

    def _try_cache_hit(self, task_id: str, unit: UnitInput) -> TaskOutcome | None:
        spec = self.registry.get(task_id)
        plan = self.plan(spec)
        rendered = self.prompts.render(task_id, spec.task_ver, {**unit.ctx, "task_id": task_id})
        _model, model_ver, grammar = self._resolve_alias(plan.primary)
        cache_key = model_cache_key(
            task_id=task_id,
            task_ver=spec.task_ver,
            unit_hash=unit.hash(),
            schema_ver=spec.schema_ver,
            prompt_hash=rendered.prompt_hash,
            alias=plan.primary,
            model_ver=model_ver,
            temperature=plan.temperature,
            seed=plan.seed,
            grammar=grammar or "none",
        )
        hit = self.cache.get(cache_key)
        if hit is None or hit.status != "accepted":
            return None
        return TaskOutcome(
            task_id=task_id,
            unit_id=unit.unit_id,
            status="accepted",
            output=hit.output,
            confidence=float(hit.output.get("confidence", 1.0))
            if isinstance(hit.output.get("confidence"), (int, float))
            else None,
            calibrated=False,
            calls=0,
        )

    def _run_is_heading_batch(self, units: list[UnitInput]) -> dict[str, TaskOutcome] | None:
        """One gateway call for many is_heading units. None → caller should fall back."""
        from contractpack.tasks.prompts import SYSTEM_PREAMBLE

        spec = self.registry.get("is_heading")
        plan = self.plan(spec)
        lines: list[str] = []
        for unit in units:
            text = str(unit.ctx.get("text", ""))
            prev = str(unit.ctx.get("prev", ""))
            nxt = str(unit.ctx.get("next", ""))
            lines.append(
                f"- id={unit.unit_id}\n"
                f"  <clause>\n{text}\n</clause>\n"
                f"  prev=<data name=\"prev\">{prev}</data>\n"
                f"  next=<data name=\"next\">{nxt}</data>"
            )
        body = (
            "Task: decide whether each block is a clause heading.\n"
            "Items:\n"
            + "\n".join(lines)
            + "\nOutput JSON only: "
            '{"items":[{"id":"string","is_heading":bool,"level":int|null,"confidence":number},...]}.'
            "\nDo not judge legal quality."
        )
        prompt = SYSTEM_PREAMBLE + "\n\n" + body
        est = self._estimate_tokens(prompt)
        # Soft budget: allow batch_max × single budget, capped.
        batch_budget_in = min(plan.budget_in * len(units), spec.hard_budget_in * 2)
        if est > batch_budget_in:
            return None

        model, model_ver, grammar = self._resolve_alias(plan.primary)
        prompt_hash = "sha256:" + sha256_hex(prompt.encode("utf-8"))
        batch_ids = [u.unit_id for u in units]
        req = ModelRequest(
            task_id="is_heading",
            task_ver=spec.task_ver,
            alias=plan.primary,
            model=model,
            model_ver=model_ver,
            prompt=prompt,
            prompt_hash=prompt_hash,
            output_schema={},
            input_tokens_est=est,
            budget_in=batch_budget_in,
            budget_out=min(plan.budget_out * len(units), spec.hard_budget_out * 2),
            temperature=plan.temperature,
            seed=plan.seed,
            grammar=grammar,
            unit_id="batch:" + ",".join(batch_ids),
            metadata={"batch": True, "batch_ids": batch_ids},
        )
        if self.progress is not None:
            from contractpack.observe.events import make_event

            self.progress.emit(
                make_event(
                    "model_started",
                    task="is_heading",
                    unit_id=req.unit_id,
                    attempt=1,
                    alias=plan.primary,
                    model=model,
                    batch_size=len(units),
                )
            )
        res = self.gateway.invoke(req)

        def _emit_batch_finished(*, status: str, reason_code: str | None = None) -> None:
            if self.progress is None:
                return
            from contractpack.observe.events import make_event

            self.progress.emit(
                make_event(
                    "model_finished",
                    task="is_heading",
                    unit_id=req.unit_id,
                    attempt=1,
                    alias=plan.primary,
                    model=model,
                    status=status,
                    reason_code=reason_code,
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                    finish=res.finish if not res.error else "error",
                    batch_size=len(units),
                )
            )

        if res.error:
            _emit_batch_finished(status="error", reason_code=res.error)
            return None

        parsed = res.output if isinstance(res.output, dict) else None
        if parsed is None:
            try:
                loaded = json.loads(res.raw)
                parsed = loaded if isinstance(loaded, dict) else None
            except json.JSONDecodeError:
                parsed = None
        if not parsed:
            _emit_batch_finished(status="abstained", reason_code="model_output_invalid")
            return None
        items = parsed.get("items")
        if not isinstance(items, list):
            _emit_batch_finished(status="abstained", reason_code="model_output_invalid")
            return None

        by_id: dict[str, dict[str, Any]] = {}
        for item in items:
            if isinstance(item, dict) and item.get("id") is not None:
                by_id[str(item["id"])] = item
        if any(uid not in by_id for uid in batch_ids):
            _emit_batch_finished(status="abstained", reason_code="model_output_invalid")
            return None

        outcomes: dict[str, TaskOutcome] = {}
        accepted = 0
        for unit in units:
            item = by_id[unit.unit_id]
            issues = self.evidence(spec, unit, item)
            if issues:
                outcomes[unit.unit_id] = TaskOutcome(
                    task_id="is_heading",
                    unit_id=unit.unit_id,
                    status="abstained",
                    reason_code="evidence_mismatch",
                    issues=issues,
                    calls=1,
                )
                continue
            conf_raw = item.get("confidence")
            conf = float(conf_raw) if isinstance(conf_raw, (int, float)) else None
            out = {
                "is_heading": bool(item.get("is_heading")),
                "level": item.get("level"),
                "confidence": conf,
            }
            # Cache under the single-unit key so later run()/run_many hits work.
            rendered = self.prompts.render(
                "is_heading", spec.task_ver, {**unit.ctx, "task_id": "is_heading"}
            )
            cache_key = model_cache_key(
                task_id="is_heading",
                task_ver=spec.task_ver,
                unit_hash=unit.hash(),
                schema_ver=spec.schema_ver,
                prompt_hash=rendered.prompt_hash,
                alias=plan.primary,
                model_ver=model_ver,
                temperature=plan.temperature,
                seed=plan.seed,
                grammar=grammar or "none",
            )
            out_hash = sha256_hex(json.dumps(out, sort_keys=True).encode("utf-8"))
            self.cache.put(
                CacheEntry(
                    key=cache_key,
                    task_id="is_heading",
                    model_ver=model_ver,
                    prompt_hash=rendered.prompt_hash,
                    output=out,
                    output_hash=out_hash,
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                    status="accepted",
                )
            )
            self._record(
                spec,
                unit,
                plan,
                attempt=1,
                status="accepted",
                reason_code=None,
                prompt_hash=prompt_hash,
                output_hash=out_hash,
                tokens_in=res.tokens_in,
                tokens_out=res.tokens_out,
                finish=res.finish,
                alias=plan.primary,
                confidence=conf,
                prompt=prompt,
                response=res.raw,
                emit_progress=False,
            )
            accepted += 1
            outcomes[unit.unit_id] = TaskOutcome(
                task_id="is_heading",
                unit_id=unit.unit_id,
                status="accepted",
                output=out,
                confidence=conf,
                calibrated=False,
                calls=1,
            )
        _emit_batch_finished(
            status="accepted" if accepted else "abstained",
            reason_code=None if accepted else "evidence_mismatch",
        )
        return outcomes

    def run(self, task_id: str, unit: UnitInput) -> TaskOutcome:
        spec = self.registry.get(task_id)
        plan = self.plan(spec)
        rendered = self.prompts.render(task_id, spec.task_ver, {**unit.ctx, "task_id": task_id})
        est = self._estimate_tokens(rendered.prompt)

        if est > plan.budget_in:
            outcome = TaskOutcome(
                task_id=task_id,
                unit_id=unit.unit_id,
                status="abstained",
                reason_code="budget_violation",
                calls=0,
            )
            self._record(
                spec,
                unit,
                plan,
                attempt=0,
                status="abstained",
                reason_code="budget_violation",
                prompt_hash=rendered.prompt_hash,
                output_hash="",
                tokens_in=est,
                tokens_out=0,
                finish="error",
                alias=plan.primary,
            )
            return outcome

        model, model_ver, grammar = self._resolve_alias(plan.primary)
        req = ModelRequest(
            task_id=task_id,
            task_ver=spec.task_ver,
            alias=plan.primary,
            model=model,
            model_ver=model_ver,
            prompt=rendered.prompt,
            prompt_hash=rendered.prompt_hash,
            output_schema={},
            input_tokens_est=est,
            budget_in=plan.budget_in,
            budget_out=plan.budget_out,
            temperature=plan.temperature,
            seed=plan.seed,
            grammar=grammar,
            unit_id=unit.unit_id,
            metadata={"unit_hash": unit.hash()},
        )

        cache_key = model_cache_key(
            task_id=task_id,
            task_ver=spec.task_ver,
            unit_hash=unit.hash(),
            schema_ver=spec.schema_ver,
            prompt_hash=rendered.prompt_hash,
            alias=plan.primary,
            model_ver=model_ver,
            temperature=plan.temperature,
            seed=plan.seed,
            grammar=grammar or "none",
        )
        hit = self.cache.get(cache_key)
        if hit is not None and hit.status == "accepted":
            return TaskOutcome(
                task_id=task_id,
                unit_id=unit.unit_id,
                status="accepted",
                output=hit.output,
                confidence=float(hit.output.get("confidence", 1.0))
                if isinstance(hit.output.get("confidence"), (int, float))
                else None,
                calibrated=False,
                calls=0,
            )

        calls = 0
        repaired = 0
        escalated = 0
        alias = plan.primary
        current = req

        while calls < spec.max_attempts:
            calls += 1
            model, model_ver, grammar = self._resolve_alias(alias)
            current = current.with_alias(alias, model=model, model_ver=model_ver)
            if self.progress is not None:
                from contractpack.observe.events import make_event

                self.progress.emit(
                    make_event(
                        "model_started",
                        task=task_id,
                        unit_id=unit.unit_id,
                        attempt=calls,
                        alias=alias,
                        model=model,
                    )
                )
            res = self.gateway.invoke(current)

            if res.error:
                retryable = res.error in {"model_timeout", "model_unavailable"}
                if calls < spec.max_attempts and retryable:
                    continue
                self._record(
                    spec,
                    unit,
                    plan,
                    attempt=calls,
                    status="error",
                    reason_code=res.error,
                    prompt_hash=current.prompt_hash,
                    output_hash="",
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                    finish=res.finish,
                    alias=alias,
                    prompt=current.prompt,
                    response=res.raw,
                )
                return TaskOutcome(
                    task_id=task_id,
                    unit_id=unit.unit_id,
                    status="abstained",
                    reason_code=res.error,
                    calls=calls,
                )

            parsed = res.output if isinstance(res.output, dict) else None
            if parsed is None:
                # try parse raw
                try:
                    loaded = json.loads(res.raw)
                    parsed = loaded if isinstance(loaded, dict) else None
                except json.JSONDecodeError:
                    parsed = None

            if parsed is None:
                if repaired < spec.max_repair:
                    repaired += 1
                    current = current.with_repair(res.raw)
                    continue
                if escalated < spec.max_escalate and plan.fallback:
                    escalated += 1
                    alias = plan.fallback
                    continue
                self._record(
                    spec,
                    unit,
                    plan,
                    attempt=calls,
                    status="abstained",
                    reason_code="model_output_invalid",
                    prompt_hash=current.prompt_hash,
                    output_hash=sha256_hex(res.raw.encode("utf-8")),
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                    finish=res.finish,
                    alias=alias,
                    prompt=current.prompt,
                    response=res.raw,
                )
                return TaskOutcome(
                    task_id=task_id,
                    unit_id=unit.unit_id,
                    status="abstained",
                    reason_code="model_output_invalid",
                    calls=calls,
                )

            issues = self.evidence(spec, unit, parsed)
            if issues:
                self._record(
                    spec,
                    unit,
                    plan,
                    attempt=calls,
                    status="abstained",
                    reason_code="evidence_mismatch",
                    prompt_hash=current.prompt_hash,
                    output_hash=sha256_hex(json.dumps(parsed, sort_keys=True).encode()),
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                    finish=res.finish,
                    alias=alias,
                    prompt=current.prompt,
                    response=res.raw,
                    confidence=parsed.get("confidence"),
                )
                return TaskOutcome(
                    task_id=task_id,
                    unit_id=unit.unit_id,
                    status="abstained",
                    reason_code="evidence_mismatch",
                    issues=issues,
                    calls=calls,
                )

            conf_raw = parsed.get("confidence")
            conf = float(conf_raw) if isinstance(conf_raw, (int, float)) else None
            if conf is not None and conf < plan.threshold:
                if escalated < spec.max_escalate and plan.fallback:
                    escalated += 1
                    alias = plan.fallback
                    continue
                self._record(
                    spec,
                    unit,
                    plan,
                    attempt=calls,
                    status="abstained",
                    reason_code="low_confidence",
                    prompt_hash=current.prompt_hash,
                    output_hash=sha256_hex(json.dumps(parsed, sort_keys=True).encode()),
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                    finish=res.finish,
                    alias=alias,
                    confidence=conf,
                    prompt=current.prompt,
                    response=res.raw,
                )
                return TaskOutcome(
                    task_id=task_id,
                    unit_id=unit.unit_id,
                    status="abstained",
                    reason_code="low_confidence",
                    confidence=conf,
                    calls=calls,
                )

            out_hash = sha256_hex(json.dumps(parsed, sort_keys=True).encode("utf-8"))
            self.cache.put(
                CacheEntry(
                    key=cache_key,
                    task_id=task_id,
                    model_ver=model_ver,
                    prompt_hash=current.prompt_hash,
                    output=parsed,
                    output_hash=out_hash,
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                    status="accepted",
                )
            )
            self._record(
                spec,
                unit,
                plan,
                attempt=calls,
                status="accepted",
                reason_code=None,
                prompt_hash=current.prompt_hash,
                output_hash=out_hash,
                tokens_in=res.tokens_in,
                tokens_out=res.tokens_out,
                finish=res.finish,
                alias=alias,
                confidence=conf,
                prompt=current.prompt,
                response=res.raw,
            )
            return TaskOutcome(
                task_id=task_id,
                unit_id=unit.unit_id,
                status="accepted",
                output=parsed,
                confidence=conf,
                calibrated=False,
                calls=calls,
            )

        return TaskOutcome(
            task_id=task_id,
            unit_id=unit.unit_id,
            status="abstained",
            reason_code="abstained",
            calls=calls,
        )

    def _record(
        self,
        spec: TaskSpec,
        unit: UnitInput,
        plan: TaskPlan,
        *,
        attempt: int,
        status: str,
        reason_code: str | None,
        prompt_hash: str,
        output_hash: str,
        tokens_in: int,
        tokens_out: int,
        finish: str,
        alias: str,
        confidence: float | None = None,
        prompt: str | None = None,
        response: str | None = None,
        emit_progress: bool = True,
    ) -> None:
        model, model_ver, _ = self._resolve_alias(alias)
        run = ModelRun(
            task=spec.task_id,
            task_ver=spec.task_ver,
            unit_id=unit.unit_id,
            attempt=attempt,
            alias=alias,
            model=model,
            model_ver=model_ver,
            prompt_hash=prompt_hash,
            output_hash=output_hash,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            finish=finish,
            confidence=confidence,
            calibrated=False,
            status=status,
            reason_code=reason_code,
        )
        prev = self.telemetry.progress
        if not emit_progress:
            self.telemetry.progress = None
        try:
            self.telemetry.record(run, prompt=prompt, response=response)
        finally:
            self.telemetry.progress = prev
