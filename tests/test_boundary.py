"""Boundary CI assertions (SCOPE.md / 边界锁定 §1.3)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from contractpack.schema_util import load_package_schema
from contractpack.tasks.registry import (
    ALLOWED_TASKS,
    FORBIDDEN_TASK_SUBSTRINGS,
    PROMPT_FORBIDDEN_PATTERNS,
    get_default_registry,
)

ROOT = Path(__file__).resolve().parents[1]

SCHEMA_FIELD_BLACKLIST = (
    "risk",
    "severity",
    "finding",
    "diff",
    "conflict",
    "recommendation",
    "violation",
    "score",
    "rank",
)

API_PATH_BLACKLIST = ("/review", "/compare", "/findings", "/opinions")


def _collect_keys(obj: object, found: set[str] | None = None) -> set[str]:
    if found is None:
        found = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            found.add(str(k))
            _collect_keys(v, found)
    elif isinstance(obj, list):
        for item in obj:
            _collect_keys(item, found)
    return found


def test_schema_field_blacklist() -> None:
    schema = load_package_schema()
    keys = _collect_keys(schema)
    # Also scan raw text for property names that might only appear as strings.
    raw = json.dumps(schema)
    offenders: list[str] = []
    for bad in SCHEMA_FIELD_BLACKLIST:
        # Match as whole property-like token (word boundary).
        if re.search(rf'"{bad}"', raw) or any(bad == k or bad in k.split("_") for k in keys):
            # Allow substrings only when the key token equals or contains as underscore segment.
            for k in keys:
                parts = re.split(r"[_\W]+", k.lower())
                if bad in parts or k.lower() == bad:
                    offenders.append(k)
            if f'"{bad}"' in raw and bad not in {o.lower() for o in offenders}:
                offenders.append(bad)
    assert not offenders, f"schema field blacklist hit: {sorted(set(offenders))}"


def test_task_registry_whitelist() -> None:
    reg = get_default_registry()
    for verb in reg.verbs():
        assert verb in ALLOWED_TASKS
    for task_id in reg.ids():
        lower = task_id.lower()
        for bad in FORBIDDEN_TASK_SUBSTRINGS:
            assert bad not in lower, f"forbidden fragment {bad!r} in task {task_id!r}"


def test_prompt_keyword_scan() -> None:
    reg = get_default_registry()
    prompts = reg.prompt_texts()
    # At least the checked-in prompts should be readable.
    assert prompts, "expected prompt files under tasks/prompts"
    hits: list[str] = []
    for task_id, text in prompts:
        lower = text.lower()
        for pat in PROMPT_FORBIDDEN_PATTERNS:
            if pat.lower() in lower or pat in text:
                hits.append(f"{task_id}:{pat}")
    assert not hits, f"prompt keyword blacklist hit: {hits}"


def test_api_path_blacklist_when_openapi_present() -> None:
    """If an OpenAPI file appears later, it must not contain review/compare paths."""
    candidates = list(ROOT.glob("**/openapi*.yaml")) + list(ROOT.glob("**/openapi*.json"))
    offenders: list[str] = []
    for path in candidates:
        text = path.read_text(encoding="utf-8")
        for bad in API_PATH_BLACKLIST:
            if bad in text:
                offenders.append(f"{path}:{bad}")
    assert not offenders, offenders
