"""ModelGateway protocol and request/response envelopes."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Protocol


@dataclass(frozen=True)
class Capabilities:
    context_window: int
    json_schema: bool
    vision: bool
    grammar: str  # json_schema | gbnf | none


@dataclass(frozen=True)
class ModelRequest:
    task_id: str
    task_ver: str
    alias: str
    model: str
    model_ver: str
    prompt: str
    prompt_hash: str
    output_schema: dict[str, Any]
    input_tokens_est: int
    budget_in: int
    budget_out: int
    temperature: float
    seed: int
    grammar: str | None = None
    unit_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def with_alias(self, alias: str, *, model: str, model_ver: str) -> ModelRequest:
        return replace(self, alias=alias, model=model, model_ver=model_ver)

    def with_repair(self, raw_error: str) -> ModelRequest:
        note = (
            "\n\nPrevious output was invalid JSON. Fix and return JSON only.\n"
            f"Error excerpt:\n{raw_error[:500]}"
        )
        return replace(self, prompt=self.prompt + note, metadata={**self.metadata, "repair": True})


@dataclass(frozen=True)
class ModelResult:
    output: dict[str, Any] | list[Any] | None
    raw: str
    model: str
    model_ver: str
    tokens_in: int
    tokens_out: int
    finish: str  # stop|length|error
    latency_ms: int
    prompt_hash: str
    cache: str  # hit|miss|bypass
    error: str | None = None


class ModelGateway(Protocol):
    def invoke(self, req: ModelRequest) -> ModelResult: ...

    def capabilities(self, alias: str) -> Capabilities: ...

    def health(self) -> bool: ...
