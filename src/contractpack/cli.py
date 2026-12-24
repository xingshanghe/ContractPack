"""Command line entry point for ContractPack 0.1.0 (+ E0 config/model skeleton)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from contractpack import __version__
from contractpack.config import ConfigError, identity_fingerprint, load_config, redact_config_dict
from contractpack.engine import Engine, run_to_dir
from contractpack.errors import ContractPackError
from contractpack.tasks.cache import build_cache


def _sets_with_doc_role(ns: argparse.Namespace) -> list[str]:
    sets = list(ns.set or [])
    doc_role = getattr(ns, "doc_role", None)
    if doc_role:
        sets.append(f"parse.doc_role={doc_role}")
    return sets


def _cmd_run(ns: argparse.Namespace) -> int:
    pkg = run_to_dir(
        ns.path,
        ns.out,
        units=ns.units,
        config=ns.config,
        profile=ns.profile,
        sets=_sets_with_doc_role(ns),
        no_model=True if ns.no_model else None,
    )
    print(
        json.dumps(
            {
                "ok": True,
                "package_id": pkg["package_id"],
                "run_id": pkg["run"]["run_id"],
                "out": str(Path(ns.out) / "contract-package.json"),
                "blocks": len(pkg["blocks"]),
                "pages": pkg["document"]["pages"],
                "tier": pkg["document"]["quality"]["tier"],
                "clauses": len(pkg.get("clauses") or []),
                "slots": len(pkg.get("slots") or []),
                "relations": len(pkg.get("relations") or []),
                "units": len(pkg.get("units") or []),
                "models": bool(pkg["run"].get("model_runs") is not None),
            },
            ensure_ascii=False,
        )
    )
    return 0


def _cmd_route(ns: argparse.Namespace) -> int:
    eng = Engine.from_config(ns.config, profile=ns.profile, sets=ns.set, no_model=ns.no_model)
    plan = eng.route(ns.path, explain=ns.explain)
    payload = plan.to_dict()
    if not ns.explain:
        payload.pop("explain", None)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _cmd_verify(ns: argparse.Namespace) -> int:
    eng = Engine()
    target = Path(ns.path)
    if target.is_dir():
        target = target / "contract-package.json"
    result = eng.verify(target)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _cmd_config_validate(ns: argparse.Namespace) -> int:
    cfg = load_config(ns.config, profile=ns.profile, sets=ns.set, no_model=ns.no_model)
    print(
        json.dumps(
            {
                "ok": True,
                "config_hash": identity_fingerprint(cfg),
                "parse.models": cfg.parse.models,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _cmd_config_show(ns: argparse.Namespace) -> int:
    cfg = load_config(ns.config, profile=ns.profile, sets=ns.set, no_model=ns.no_model)
    data = cfg.to_dict()
    if ns.redact:
        data = redact_config_dict(data)
    if ns.effective:
        data["_config_hash"] = identity_fingerprint(cfg)
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def _cmd_models_list(ns: argparse.Namespace) -> int:
    from contractpack.config import redact_config_dict

    cfg = load_config(ns.config, profile=ns.profile, sets=ns.set)
    payload = {
        "aliases": {k: v.__dict__ for k, v in cfg.models.aliases.items()},
        "providers": {k: v.__dict__ for k, v in cfg.models.providers.items()},
        "tasks": sorted(cfg.models.tasks),
    }
    # Redact inline provider secrets (api_key) before printing.
    redacted = redact_config_dict({"models": {"providers": payload["providers"]}})
    payload["providers"] = (redacted.get("models") or {}).get("providers") or payload["providers"]
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def _cmd_models_ping(ns: argparse.Namespace) -> int:
    eng = Engine.from_config(
        ns.config,
        profile=ns.profile,
        sets=ns.set or ["parse.models=on"],
    )
    ok = True
    if eng.gateway is not None and hasattr(eng.gateway, "health"):
        ok = bool(eng.gateway.health())
    print(json.dumps({"ok": ok, "alias": ns.alias}, ensure_ascii=False))
    return 0 if ok else 1


def _cmd_cache_stats(ns: argparse.Namespace) -> int:
    cfg = load_config(ns.config, profile=ns.profile, sets=ns.set)
    cache = build_cache(
        enabled=cfg.cache.enabled,
        backend=cfg.cache.backend,
        dir_path=cfg.cache.dir,
    )
    print(json.dumps(cache.stats(), ensure_ascii=False, indent=2))
    return 0


def _cmd_cache_clear(ns: argparse.Namespace) -> int:
    cfg = load_config(ns.config, profile=ns.profile, sets=ns.set)
    cache = build_cache(
        enabled=cfg.cache.enabled,
        backend=cfg.cache.backend,
        dir_path=cfg.cache.dir,
    )
    n = cache.clear()
    print(json.dumps({"ok": True, "cleared": n}, ensure_ascii=False))
    return 0


def _cmd_package(_ns: argparse.Namespace) -> int:
    print(
        "package subcommand: use `contractpack run PATH --out DIR` "
        "(parse+package combined).",
        file=sys.stderr,
    )
    return 2


def _cmd_trace(ns: argparse.Namespace) -> int:
    eng = Engine()
    result = eng.trace(ns.path, clause_key=ns.clause)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _cmd_fields(ns: argparse.Namespace) -> int:
    from contractpack.fields import build_field_index, load_package, query_fields

    try:
        pkg = load_package(ns.path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    if ns.field or ns.q:
        hits = query_fields(pkg, field=ns.field, q=ns.q, limit=ns.limit)
        print(
            json.dumps(
                {"ok": True, "field": ns.field, "q": ns.q, "hits": hits, "count": len(hits)},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    print(json.dumps(build_field_index(pkg), ensure_ascii=False, indent=2))
    return 0


def _cmd_observe_run(ns: argparse.Namespace) -> int:
    from contractpack.observe.tui import run_observe_job, textual_available

    if not textual_available():
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "textual not installed; pip install 'contractpack[observe]'",
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2

    def worker(sink) -> None:
        run_to_dir(
            ns.path,
            ns.out,
            units=ns.units,
            config=ns.config,
            profile=ns.profile,
            sets=_sets_with_doc_role(ns),
            no_model=True if ns.no_model else None,
            progress=sink,
        )

    return run_observe_job(worker=worker, title_source=str(ns.path))


def _cmd_observe_watch(ns: argparse.Namespace) -> int:
    from contractpack.observe.tui import run_observe_watch, textual_available

    if not textual_available():
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "textual not installed; pip install 'contractpack[observe]'",
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    return run_observe_watch(ns.path)


def _cmd_observe_ui(ns: argparse.Namespace) -> int:
    from contractpack.observe.web import serve_observe_ui

    try:
        return serve_observe_ui(
            ns.out,
            host=ns.host,
            port=ns.port,
            open_browser=ns.open,
            api_port=ns.api_port,
            api_host=ns.api_host,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


def _cmd_replay(ns: argparse.Namespace) -> int:
    eng = Engine.from_config(ns.config, profile=ns.profile, sets=ns.set, no_model=ns.no_model)
    result = eng.replay(
        ns.path,
        from_stage=ns.from_stage,
        mode=ns.mode,
        source_path=ns.source,
        out_dir=ns.out,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="contractpack",
        description="Structure-first, evidence-anchored parsing engine for large contracts.",
    )
    parser.add_argument("--version", action="version", version=f"contractpack {__version__}")
    parser.add_argument("--config", default=None, help="path to contractpack.toml")
    parser.add_argument("--profile", default=None, help="overlay profile name")
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        help="override config key (section.key=value); repeatable",
    )
    parser.add_argument(
        "--no-model",
        action="store_true",
        help="force parse.models=off (rules-only; skip auto escalation)",
    )

    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p_run = sub.add_parser("run", help="ingest → route → parse → package → write out/")
    p_run.add_argument("path", help="input DOCX or text PDF")
    p_run.add_argument("--out", required=True, help="output directory")
    p_run.add_argument(
        "--units",
        action="store_true",
        help="build S6 units (also on when parse.stages includes S6)",
    )
    p_run.add_argument(
        "--doc-role",
        choices=("contract", "tender", "bid_response"),
        default=None,
        help="document role for semantic rule routing (default: contract)",
    )
    p_run.set_defaults(func=_cmd_run)

    p_route = sub.add_parser("route", help="print RoutePlan for an input file")
    p_route.add_argument("path", help="input file")
    p_route.add_argument(
        "--explain",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="include explain[] rule hits (default: true)",
    )
    p_route.set_defaults(func=_cmd_route)

    p_verify = sub.add_parser("verify", help="validate package schema + hash + ledger")
    p_verify.add_argument("path", help="package JSON file or run output directory")
    p_verify.set_defaults(func=_cmd_verify)

    p_cfg = sub.add_parser("config", help="validate / show effective configuration")
    cfg_sub = p_cfg.add_subparsers(dest="config_cmd", required=True)
    p_val = cfg_sub.add_parser("validate", help="validate merged config")
    p_val.set_defaults(func=_cmd_config_validate)
    p_show = cfg_sub.add_parser("show", help="print merged config")
    p_show.add_argument("--effective", action="store_true", help="include config_hash")
    p_show.add_argument("--redact", action="store_true", help="redact secrets")
    p_show.set_defaults(func=_cmd_config_show)

    p_models = sub.add_parser("models", help="list / ping model aliases")
    m_sub = p_models.add_subparsers(dest="models_cmd", required=True)
    m_list = m_sub.add_parser("list", help="list providers/aliases/tasks")
    m_list.set_defaults(func=_cmd_models_list)
    m_ping = m_sub.add_parser("ping", help="health-check gateway")
    m_ping.add_argument("alias", nargs="?", default="small")
    m_ping.set_defaults(func=_cmd_models_ping)

    p_cache = sub.add_parser("cache", help="cache stats / clear")
    c_sub = p_cache.add_subparsers(dest="cache_cmd", required=True)
    c_stats = c_sub.add_parser("stats", help="show cache stats")
    c_stats.set_defaults(func=_cmd_cache_stats)
    c_clear = c_sub.add_parser("clear", help="clear cache")
    c_clear.set_defaults(func=_cmd_cache_clear)

    p_pkg = sub.add_parser("package", help="reserved alias; use run")
    p_pkg.add_argument("args", nargs="*")
    p_pkg.set_defaults(func=_cmd_package)

    p_trace = sub.add_parser("trace", help="trace a clause back to spans/blocks")
    p_trace.add_argument("path", help="package JSON file or run output directory")
    p_trace.add_argument("--clause", required=True, help="clause key to trace")
    p_trace.set_defaults(func=_cmd_trace)

    p_fields = sub.add_parser(
        "fields",
        help="index/query package slots by field alias (合同名称/编号/单位/…)",
    )
    p_fields.add_argument("path", help="package JSON file or run output directory")
    p_fields.add_argument(
        "--field",
        default=None,
        help="field name or Chinese alias (合同名称/编号/单位/类型/日期/承办人/当事人)",
    )
    p_fields.add_argument("--q", default=None, help="substring filter on slot value")
    p_fields.add_argument("--limit", type=int, default=100, help="max hits (default 100)")
    p_fields.set_defaults(func=_cmd_fields)

    p_replay = sub.add_parser("replay", help="replay a previous run (cache|rerun)")
    p_replay.add_argument("path", help="previous run output directory")
    p_replay.add_argument("--from", dest="from_stage", default="S0", help="from stage (reserved)")
    p_replay.add_argument(
        "--mode",
        choices=("cache", "rerun"),
        default="cache",
        help="cache=verify stored package; rerun=re-parse source",
    )
    p_replay.add_argument("--source", default=None, help="original input path (required for rerun)")
    p_replay.add_argument("--out", default=None, help="output dir for rerun package")
    p_replay.set_defaults(func=_cmd_replay)

    p_obs = sub.add_parser("observe", help="observe a run (web UI / optional Textual TUI)")
    obs_sub = p_obs.add_subparsers(dest="observe_cmd", required=True)
    p_obs_ui = obs_sub.add_parser(
        "ui",
        help="local web dashboard at /dashboard.html (stdlib HTTP, no extra deps)",
    )
    p_obs_ui.add_argument(
        "--out",
        required=True,
        help="fixed output root (created if missing; Pack writes under out/YYYY-MM-DD/<file>/<task_id>/)",
    )
    p_obs_ui.add_argument("--host", default="127.0.0.1", help="bind host (default 127.0.0.1)")
    p_obs_ui.add_argument("--port", type=int, default=8765, help="UI bind port (default 8765)")
    p_obs_ui.add_argument(
        "--api-port",
        type=int,
        default=None,
        help="optional separate service/API port (health + /api/* only)",
    )
    p_obs_ui.add_argument(
        "--api-host",
        default=None,
        help="bind host for --api-port (default: same as --host)",
    )
    p_obs_ui.add_argument(
        "--open",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="open browser to /dashboard.html (default: true)",
    )
    p_obs_ui.set_defaults(func=_cmd_observe_ui)
    p_obs_run = obs_sub.add_parser("run", help="run parse/package with live Textual TUI")
    p_obs_run.add_argument("path", help="input document")
    p_obs_run.add_argument("--out", required=True, help="output directory")
    p_obs_run.add_argument(
        "--units",
        action="store_true",
        help="build S6 units (also on when parse.stages includes S6)",
    )
    p_obs_run.add_argument(
        "--doc-role",
        choices=("contract", "tender", "bid_response"),
        default=None,
        help="document role for semantic rule routing (default: contract)",
    )
    p_obs_run.set_defaults(func=_cmd_observe_run)
    p_obs_watch = obs_sub.add_parser("watch", help="tail out/trace/events.jsonl in Textual TUI")
    p_obs_watch.add_argument("path", help="run output directory")
    p_obs_watch.set_defaults(func=_cmd_observe_watch)

    from contractpack.observe.cli_cmds import register_observe_commands

    register_observe_commands(obs_sub)

    from contractpack.tools.cli_cmds import register_mcp_commands, register_tools_commands

    p_tools = sub.add_parser("tools", help="agent tool schemas / offline invoke (OpenAI-compatible)")
    tools_sub = p_tools.add_subparsers(dest="tools_cmd", required=True)
    register_tools_commands(tools_sub)

    p_mcp = sub.add_parser("mcp", help="MCP stdio server (requires contractpack[mcp])")
    mcp_sub = p_mcp.add_subparsers(dest="mcp_cmd", required=True)
    register_mcp_commands(mcp_sub)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    ns = parser.parse_args(argv)

    if ns.command is None:
        parser.print_help()
        return 0

    try:
        return int(ns.func(ns))
    except (ContractPackError, ConfigError) as exc:
        print(
            json.dumps(
                {"ok": False, "reason": exc.reason.value, "error": str(exc)},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
