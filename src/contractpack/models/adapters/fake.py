"""Fake model adapter for offline / CI tests."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from contractpack.hashing import sha256_hex
from contractpack.models.gateway import Capabilities, ModelRequest, ModelResult


@dataclass
class FakeAdapter:
    """Scripted responses keyed by sha256(task_id + unit_hash) or task_id fallback."""

    fixtures: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    default_by_task: dict[str, dict[str, Any]] = field(default_factory=dict)
    calls: list[ModelRequest] = field(default_factory=list)
    alias_caps: dict[str, Capabilities] = field(default_factory=dict)
    _cursors: dict[str, int] = field(default_factory=dict)

    def register(self, key: str, responses: list[dict[str, Any]]) -> None:
        self.fixtures[key] = list(responses)
        self._cursors[key] = 0

    def set_default(self, task_id: str, response: dict[str, Any]) -> None:
        self.default_by_task[task_id] = response

    @staticmethod
    def fixture_key(task_id: str, unit_hash: str) -> str:
        return sha256_hex(f"{task_id}:{unit_hash}".encode())

    def invoke(self, req: ModelRequest) -> ModelResult:
        self.calls.append(req)
        started = time.perf_counter()
        unit_hash = str((req.metadata or {}).get("unit_hash", req.unit_id or ""))
        key = self.fixture_key(req.task_id, unit_hash)

        script = None
        if key in self.fixtures:
            idx = self._cursors.get(key, 0)
            seq = self.fixtures[key]
            if idx < len(seq):
                script = seq[idx]
                self._cursors[key] = idx + 1
        if script is None and req.task_id in self.default_by_task:
            script = self.default_by_task[req.task_id]
        if script is None:
            # Empty default: valid JSON object so schema path can decide.
            script = {"output": {}, "finish": "stop"}

        # Injection kinds.
        kind = script.get("inject")
        if kind == "timeout":
            return ModelResult(
                output=None,
                raw="",
                model=req.model,
                model_ver=req.model_ver,
                tokens_in=req.input_tokens_est,
                tokens_out=0,
                finish="error",
                latency_ms=int((time.perf_counter() - started) * 1000),
                prompt_hash=req.prompt_hash,
                cache="miss",
                error="model_timeout",
            )
        if kind == "unavailable":
            return ModelResult(
                output=None,
                raw="",
                model=req.model,
                model_ver=req.model_ver,
                tokens_in=req.input_tokens_est,
                tokens_out=0,
                finish="error",
                latency_ms=int((time.perf_counter() - started) * 1000),
                prompt_hash=req.prompt_hash,
                cache="miss",
                error="model_unavailable",
            )
        if kind == "invalid_json":
            raw = script.get("raw", "{not-json")
            return ModelResult(
                output=None,
                raw=raw,
                model=req.model,
                model_ver=req.model_ver,
                tokens_in=req.input_tokens_est,
                tokens_out=5,
                finish="stop",
                latency_ms=int((time.perf_counter() - started) * 1000),
                prompt_hash=req.prompt_hash,
                cache="miss",
                error=None,
            )

        output = script.get("output", {})
        batch_ids = (req.metadata or {}).get("batch_ids")
        if batch_ids and isinstance(output, dict) and "items" not in output:
            # Expand single-task default into a batch envelope for run_many tests.
            base = output if isinstance(output, dict) else {}
            output = {
                "items": [
                    {
                        "id": uid,
                        "is_heading": base.get("is_heading", True),
                        "level": base.get("level", 1),
                        "confidence": base.get("confidence", 0.9),
                    }
                    for uid in batch_ids
                ]
            }

        raw = script.get("raw")
        if raw is None:
            raw = json.dumps(output, ensure_ascii=False)
        try:
            parsed: dict[str, Any] | list[Any] | None
            if isinstance(output, (dict, list)):
                parsed = output
            else:
                parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None

        return ModelResult(
            output=parsed,
            raw=raw if isinstance(raw, str) else json.dumps(raw),
            model=req.model,
            model_ver=req.model_ver,
            tokens_in=int(script.get("tokens_in", req.input_tokens_est)),
            tokens_out=int(script.get("tokens_out", 16)),
            finish=str(script.get("finish", "stop")),
            latency_ms=int((time.perf_counter() - started) * 1000),
            prompt_hash=req.prompt_hash,
            cache="miss",
            error=script.get("error"),
        )

    def capabilities(self, alias: str) -> Capabilities:
        if alias in self.alias_caps:
            return self.alias_caps[alias]
        return Capabilities(
            context_window=4096,
            json_schema=True,
            vision=False,
            grammar="json_schema",
        )

    def health(self) -> bool:
        return True

    def call_count(self) -> int:
        return len(self.calls)

    def reset_calls(self) -> None:
        self.calls.clear()
