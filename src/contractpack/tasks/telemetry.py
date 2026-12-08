"""ModelRun telemetry records (package-stable subset + optional JSONL)."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

_PII_PATTERNS = [
    (re.compile(r"\b\d{17}[\dXx]\b"), "[IDCARD]"),
    (re.compile(r"\b\d{16,19}\b"), "[CARD]"),
    (re.compile(r"\b1\d{10}\b"), "[PHONE]"),
]


@dataclass(frozen=True)
class ModelRun:
    task: str
    task_ver: str
    unit_id: str
    attempt: int
    alias: str
    model: str
    model_ver: str
    prompt_hash: str
    output_hash: str
    tokens_in: int
    tokens_out: int
    finish: str
    confidence: float | None
    calibrated: bool
    status: str  # accepted | abstained | error
    reason_code: str | None = None

    def to_package_dict(self) -> dict[str, Any]:
        """Deterministic fields only (no latency/cache/raw)."""
        return asdict(self)


def sort_model_runs(runs: list[ModelRun]) -> list[ModelRun]:
    return sorted(runs, key=lambda r: (r.task, r.unit_id, r.attempt))


def redact_text(text: str) -> str:
    out = text
    for pat, repl in _PII_PATTERNS:
        out = pat.sub(repl, out)
    return out


class TelemetryRecorder:
    def __init__(
        self,
        *,
        log_jsonl: bool = True,
        redact_pii: bool = True,
        store_prompts: bool = False,
        store_responses: bool = False,
        trace_dir: Path | None = None,
        progress: Any | None = None,
    ) -> None:
        self.log_jsonl = log_jsonl
        self.redact_pii = redact_pii
        self.store_prompts = store_prompts
        self.store_responses = store_responses
        self.trace_dir = trace_dir
        self.progress = progress
        self.runs: list[ModelRun] = []
        self._seq = 0

    def record(self, run: ModelRun, *, prompt: str | None = None, response: str | None = None) -> None:
        self.runs.append(run)
        if self.progress is not None:
            from contractpack.observe.events import make_event

            self.progress.emit(
                make_event(
                    "model_finished",
                    task=run.task,
                    unit_id=run.unit_id,
                    attempt=run.attempt,
                    alias=run.alias,
                    model=run.model,
                    status=run.status,
                    reason_code=run.reason_code,
                    tokens_in=run.tokens_in,
                    tokens_out=run.tokens_out,
                    finish=run.finish,
                    confidence=run.confidence,
                )
            )
        if not self.trace_dir:
            return
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        prompt_rel: str | None = None
        response_rel: str | None = None
        stem = None
        try:
            from contractpack.observe.content import safe_io_stem

            stem = safe_io_stem(run.task, run.unit_id, run.attempt)
        except Exception:
            stem = f"{run.task}_{run.unit_id}_a{run.attempt}".replace("/", "_")[:180]

        if self.store_prompts and prompt is not None:
            pdir = self.trace_dir / "prompts"
            pdir.mkdir(exist_ok=True)
            text = redact_text(prompt) if self.redact_pii else prompt
            # Stable name for observe UI + hash alias for dedupe.
            dest = pdir / f"{stem}.txt"
            dest.write_text(text, encoding="utf-8")
            alias = pdir / f"{run.prompt_hash.replace(':', '_')}.txt"
            if not alias.exists():
                alias.write_text(text, encoding="utf-8")
            prompt_rel = f"trace/prompts/{dest.name}"
        if self.store_responses and response is not None:
            rdir = self.trace_dir / "responses"
            rdir.mkdir(exist_ok=True)
            self._seq += 1
            text = redact_text(response) if self.redact_pii else response
            dest = rdir / f"{stem}.txt"
            dest.write_text(text, encoding="utf-8")
            response_rel = f"trace/responses/{dest.name}"
        if self.log_jsonl:
            path = self.trace_dir / "model-runs.jsonl"
            payload = run.to_package_dict()
            if prompt_rel:
                payload["prompt_path"] = prompt_rel
            if response_rel:
                payload["response_path"] = response_rel
            line = json.dumps(payload, ensure_ascii=False)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def package_runs(self) -> list[dict[str, Any]]:
        return [r.to_package_dict() for r in sort_model_runs(self.runs)]
