"""CLI for ``contractpack tools …`` and ``contractpack mcp …``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from contractpack.tools.handlers import invoke
from contractpack.tools.openai_tools import as_openai_tools
from contractpack.tools.session import ToolSession


def _print(payload: Any) -> int:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(text)
    if isinstance(payload, dict) and payload.get("ok") is False:
        return 1
    return 0


def _session_from_ns(ns: argparse.Namespace) -> ToolSession:
    out = Path(ns.out)
    session = ToolSession(
        out_root=out,
        active_run=getattr(ns, "active_run", "") or "",
        profile=getattr(ns, "profile", None),
        config=Path(ns.config) if getattr(ns, "config", None) else None,
        sets=tuple(getattr(ns, "set", None) or ()),
        no_model=True if getattr(ns, "no_model", False) else None,
    )
    return session.ensure_out_root()


def cmd_tools_schemas(ns: argparse.Namespace) -> int:
    fmt = (getattr(ns, "format", None) or "openai").strip().lower()
    if fmt != "openai":
        print(
            json.dumps({"ok": False, "error": f"unsupported format: {fmt}"}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(as_openai_tools(), ensure_ascii=False, indent=2))
    return 0


def cmd_tools_session(ns: argparse.Namespace) -> int:
    session = _session_from_ns(ns)
    pkg = session.resolve_package_dir()
    return _print(
        {
            "ok": True,
            "out_root": str(session.out_root),
            "active_run": session.active_run,
            "profile": session.profile or "",
            "package_dir": str(pkg) if pkg else None,
            "has_package": pkg is not None,
        }
    )


def cmd_tools_call(ns: argparse.Namespace) -> int:
    session = _session_from_ns(ns)
    raw = getattr(ns, "args_json", None) or "{}"
    try:
        arguments = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(
            json.dumps({"ok": False, "error": f"invalid --args JSON: {exc}"}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    if not isinstance(arguments, dict):
        print(
            json.dumps({"ok": False, "error": "--args must be a JSON object"}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    payload, new_session = invoke(ns.tool, arguments, session)
    if new_session is not None:
        payload = {**payload, "active_run": new_session.active_run}
    return _print(payload)


def cmd_mcp_serve(ns: argparse.Namespace) -> int:
    try:
        import mcp  # noqa: F401
        from contractpack.tools.mcp_server import run_stdio
    except ImportError:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "mcp extra not installed; run: pip install 'contractpack[mcp]'",
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    session = _session_from_ns(ns)
    return run_stdio(session)


def register_tools_commands(tools_sub: argparse._SubParsersAction[Any]) -> None:
    p_schemas = tools_sub.add_parser("schemas", help="dump OpenAI/Ollama-compatible tools JSON")
    p_schemas.add_argument(
        "--format",
        default="openai",
        choices=("openai",),
        help="schema format (default: openai)",
    )
    p_schemas.set_defaults(func=cmd_tools_schemas)

    p_session = tools_sub.add_parser("session", help="show tools session binding")
    p_session.add_argument("--out", required=True, help="output root")
    p_session.add_argument("--active-run", default="", help="relative active run under --out")
    p_session.add_argument("--profile", default=None, help="default profile for parse_contract")
    p_session.add_argument("--config", default=None, help="optional config path")
    p_session.add_argument("--set", action="append", default=[], help="config override key=value")
    p_session.add_argument("--no-model", action="store_true", help="force rules-only parses")
    p_session.set_defaults(func=cmd_tools_session)

    p_call = tools_sub.add_parser("call", help="invoke one agent tool offline")
    p_call.add_argument("tool", help="tool name (e.g. search_contract)")
    p_call.add_argument("--out", required=True, help="output root")
    p_call.add_argument("--active-run", default="", help="relative active run under --out")
    p_call.add_argument("--profile", default=None, help="default profile for parse_contract")
    p_call.add_argument("--config", default=None, help="optional config path")
    p_call.add_argument("--set", action="append", default=[], help="config override key=value")
    p_call.add_argument("--no-model", action="store_true", help="force rules-only parses")
    p_call.add_argument(
        "--args",
        dest="args_json",
        default="{}",
        help='JSON object of tool arguments (e.g. \'{"q":"付款"}\')',
    )
    p_call.set_defaults(func=cmd_tools_call)


def register_mcp_commands(mcp_sub: argparse._SubParsersAction[Any]) -> None:
    p_serve = mcp_sub.add_parser("serve", help="run MCP stdio server (requires contractpack[mcp])")
    p_serve.add_argument("--out", required=True, help="output root for packages / active runs")
    p_serve.add_argument("--active-run", default="", help="initial relative active run")
    p_serve.add_argument("--profile", default=None, help="default model profile")
    p_serve.add_argument("--config", default=None, help="optional config path")
    p_serve.add_argument("--set", action="append", default=[], help="config override key=value")
    p_serve.add_argument("--no-model", action="store_true", help="force rules-only parses")
    p_serve.set_defaults(func=cmd_mcp_serve)
