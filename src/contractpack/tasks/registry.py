"""TaskRegistry — whitelist of narrow structural model tasks."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from contractpack.config import Config

ALLOWED_TASKS = frozenset(
    {
        "extract",
        "classify",
        "select",
        "repair",
        "continue",
        "detect_structure",
    }
)

KNOWN_TASK_IDS: dict[str, str] = {
    "page_triage": "detect_structure",
    "is_heading": "classify",
    "repair_numbering": "repair",
    "extract_slots": "extract",
    "link_ref": "select",
    "match_definition": "select",
    "table_continue": "continue",
    "table_structure": "detect_structure",
    "classify_clause": "classify",
}

FORBIDDEN_TASK_SUBSTRINGS = ("judge", "evaluate", "score")

PROMPT_FORBIDDEN_PATTERNS = (
    "是否合理",
    "是否公平",
    "风险",
    "建议",
    "please evaluate",
    "assess whether",
    "is it fair",
)


@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    verb: str
    schema_ver: str = "cp/1.0"
    task_ver: str = "1.0"
    prompt_path: str | None = None
    prompt_ver: str = "1.0"
    input_schema: str | None = None
    output_schema: str | None = None
    budget_in: int = 1800
    budget_out: int = 300
    hard_budget_in: int = 2400
    hard_budget_out: int = 500
    batch_min: int = 1
    batch_max: int = 6
    batch_hard_max: int = 8
    max_attempts: int = 3
    max_repair: int = 1
    max_escalate: int = 1
    model_chain: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    deterministic: bool = True
    # Legacy aliases kept for older callers.
    max_retries: int = 1
    escalate_once: bool = True
    meta: dict[str, Any] = field(default_factory=dict)


class TaskRegistry:
    def __init__(self) -> None:
        self._tasks: dict[str, TaskSpec] = {}

    def register(self, spec: TaskSpec) -> None:
        verb = spec.verb
        if verb not in ALLOWED_TASKS:
            raise ValueError(f"task verb not allowed: {verb!r}")
        lower_id = spec.task_id.lower()
        for bad in FORBIDDEN_TASK_SUBSTRINGS:
            if bad in lower_id or bad in verb.lower():
                raise ValueError(f"forbidden task name fragment {bad!r} in {spec.task_id!r}")
        self._tasks[spec.task_id] = spec

    def get(self, task_id: str) -> TaskSpec:
        return self._tasks[task_id]

    def ids(self) -> list[str]:
        return sorted(self._tasks)

    def verbs(self) -> set[str]:
        return {t.verb for t in self._tasks.values()}

    def prompt_texts(self, root: Path | None = None) -> list[tuple[str, str]]:
        base = root or Path(__file__).resolve().parent / "prompts"
        out: list[tuple[str, str]] = []
        for spec in self._tasks.values():
            if not spec.prompt_path:
                continue
            path = Path(spec.prompt_path)
            if not path.is_absolute():
                path = base / path
            if path.is_file():
                out.append((spec.task_id, path.read_text(encoding="utf-8")))
        return out

    def require_prompts(self) -> None:
        missing = [tid for tid in self.ids() if not any(t == tid for t, _ in self.prompt_texts())]
        if missing:
            raise FileNotFoundError(f"missing prompt templates for tasks: {missing}")

    def apply_config(self, cfg: Config) -> TaskRegistry:
        """Return a new registry with config overrides merged (hard caps enforced)."""
        out = TaskRegistry()
        for task_id, spec in self._tasks.items():
            override = cfg.models.tasks.get(task_id)
            if override is None:
                out.register(spec)
                continue
            budget_in = spec.budget_in
            budget_out = spec.budget_out
            batch_max = spec.batch_max
            chain = list(spec.model_chain)
            if override.budget_in is not None:
                budget_in = min(override.budget_in, spec.hard_budget_in)
            if override.budget_out is not None:
                budget_out = min(override.budget_out, spec.hard_budget_out)
            if override.batch_max is not None:
                batch_max = min(override.batch_max, spec.batch_hard_max)
            if override.model:
                chain = [override.model] + [c for c in chain if c != override.model]
            if override.escalate_to and override.escalate_to not in chain:
                chain.append(override.escalate_to)
            out.register(
                replace(
                    spec,
                    budget_in=budget_in,
                    budget_out=budget_out,
                    batch_max=batch_max,
                    model_chain=tuple(chain),
                )
            )
        return out


def get_default_registry() -> TaskRegistry:
    reg = TaskRegistry()
    defaults: dict[str, dict[str, Any]] = {
        "page_triage": {"budget_in": 400, "budget_out": 40, "batch_max": 1, "model_chain": ("small",)},
        "is_heading": {
            "budget_in": 700,
            "budget_out": 80,
            "batch_max": 8,
            "model_chain": ("small",),
            "evidence": ("level",),
        },
        "repair_numbering": {
            "budget_in": 1800,
            "budget_out": 120,
            "batch_max": 1,
            "model_chain": ("mid",),
            "evidence": ("level",),
        },
        "extract_slots": {
            "budget_in": 1800,
            "budget_out": 300,
            "batch_max": 6,
            "model_chain": ("mid",),
            "evidence": ("span",),
        },
        "link_ref": {"budget_in": 1200, "budget_out": 120, "batch_max": 4, "model_chain": ("mid",)},
        "match_definition": {
            "budget_in": 800,
            "budget_out": 80,
            "batch_max": 4,
            "model_chain": ("small",),
        },
        "table_continue": {
            "budget_in": 1800,
            "budget_out": 300,
            "batch_max": 1,
            "model_chain": ("mid",),
        },
        "table_structure": {
            "budget_in": 1800,
            "budget_out": 300,
            "batch_max": 1,
            "model_chain": ("mid",),
        },
        "classify_clause": {
            "budget_in": 500,
            "budget_out": 40,
            "batch_max": 8,
            "model_chain": ("small",),
            "evidence": ("type",),
        },
    }
    for task_id, verb in KNOWN_TASK_IDS.items():
        extra = defaults.get(task_id, {})
        reg.register(
            TaskSpec(
                task_id=task_id,
                verb=verb,
                prompt_path=f"{task_id}.txt",
                **extra,
            )
        )
    return reg
