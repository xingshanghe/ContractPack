"""Best-effort JSON extraction from model text (fences, thinking tags)."""

from __future__ import annotations

import json
import re
from typing import Any

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*([\s\S]*?)```")


def extract_json(text: str) -> dict[str, Any] | list[Any] | None:
    """Parse JSON from model output; tolerate fences and thinking wrappers."""
    if not text or not text.strip():
        return None
    cleaned = _THINK_RE.sub("", text).strip()
    candidates = [cleaned]
    for match in _FENCE_RE.finditer(cleaned):
        candidates.insert(0, match.group(1).strip())
    # Also try first {...} / [...] slice if full parse fails.
    for candidate in candidates:
        parsed = _try_load(candidate)
        if parsed is not None:
            return parsed
        sliced = _slice_json(candidate)
        if sliced is not None:
            parsed = _try_load(sliced)
            if parsed is not None:
                return parsed
    return None


def _try_load(text: str) -> dict[str, Any] | list[Any] | None:
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None
    if isinstance(value, (dict, list)):
        return value
    return None


def _slice_json(text: str) -> str | None:
    start_obj = text.find("{")
    start_arr = text.find("[")
    starts = [i for i in (start_obj, start_arr) if i >= 0]
    if not starts:
        return None
    start = min(starts)
    opener = text[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None
