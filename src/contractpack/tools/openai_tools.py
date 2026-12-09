"""OpenAI / Ollama-compatible function-calling tools + dispatch."""

from __future__ import annotations

import json
from typing import Any

from contractpack.tools.handlers import invoke
from contractpack.tools.schemas import tool_definitions
from contractpack.tools.session import ToolSession


def as_openai_tools() -> list[dict[str, Any]]:
    """Return tools array suitable for OpenAI / Ollama chat ``tools`` parameter."""
    out: list[dict[str, Any]] = []
    for d in tool_definitions():
        out.append(
            {
                "type": "function",
                "function": {
                    "name": d["name"],
                    "description": d["description"],
                    "parameters": d["parameters"],
                },
            }
        )
    return out


def dispatch_tool_call(
    tool_call: dict[str, Any],
    session: ToolSession,
    *,
    run_to_dir: Any | None = None,
) -> tuple[dict[str, Any], ToolSession | None]:
    """Dispatch one OpenAI-style tool_call object.

    Accepts shapes:
    - ``{"function": {"name": "...", "arguments": "{...}"|dict}}``
    - ``{"name": "...", "arguments": "{...}"|dict}``
    """
    fn = tool_call.get("function") if isinstance(tool_call.get("function"), dict) else tool_call
    name = str((fn or {}).get("name") or "").strip()
    raw_args = (fn or {}).get("arguments", {})
    if isinstance(raw_args, str):
        text = raw_args.strip()
        if not text:
            args: dict[str, Any] = {}
        else:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                return {"ok": False, "error": f"invalid tool arguments JSON: {exc}"}, None
            if not isinstance(parsed, dict):
                return {"ok": False, "error": "tool arguments must be a JSON object"}, None
            args = parsed
    elif isinstance(raw_args, dict):
        args = dict(raw_args)
    elif raw_args is None:
        args = {}
    else:
        return {"ok": False, "error": "tool arguments must be a JSON object or string"}, None
    return invoke(name, args, session, run_to_dir=run_to_dir)
