"""CLI handlers for ``contractpack observe …`` (offline facade + remote session)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from contractpack.observe import facade as obs_facade
from contractpack.observe.client import ObserveClient, ObserveClientError


def _print(payload: dict[str, Any], *, err: bool = False) -> int:
    stream = sys.stderr if err else sys.stdout
    print(json.dumps(payload, ensure_ascii=False, indent=2), file=stream)
    return 0 if payload.get("ok", True) and not err else 1


def _parse_provider_urls(values: list[str] | None) -> dict[str, str | None]:
    """Parse ``name=URL`` pairs; empty URL clears override."""
    out: dict[str, str | None] = {}
    for raw in values or []:
        if "=" not in raw:
            raise ValueError(f"provider-url must be name=URL, got {raw!r}")
        name, url = raw.split("=", 1)
        name = name.strip()
        url = url.strip()
        if not name:
            raise ValueError(f"empty provider name in {raw!r}")
        out[name] = url if url else None
    return out


def _parse_provider_keys(values: list[str] | None) -> list[dict[str, Any]]:
    """Parse ``name=KEY`` pairs into provider_groups patches (empty KEY clears)."""
    groups: list[dict[str, Any]] = []
    for raw in values or []:
        if "=" not in raw:
            raise ValueError(f"provider-key must be name=KEY, got {raw!r}")
        name, key = raw.split("=", 1)
        name = name.strip()
        if not name:
            raise ValueError(f"empty provider name in {raw!r}")
        groups.append(
            {
                "id": name,
                "api_key": key,
                "use_api_key": bool(key.strip()),
            }
        )
    return groups


def cmd_search(ns: argparse.Namespace) -> int:
    return _print(obs_facade.search(ns.path, ns.q, limit=ns.limit))


def cmd_content(ns: argparse.Namespace) -> int:
    return _print(
        obs_facade.content(
            ns.path,
            ns.kind,
            offset=ns.offset,
            limit=ns.limit,
            q=ns.q,
            as_view=ns.as_view,
        )
    )


def cmd_export_llm(ns: argparse.Namespace) -> int:
    keys = [k for k in (ns.keys or "").split(",") if k.strip()] or None
    units = [u for u in (ns.units or "").split(",") if u.strip()] or None
    payload = obs_facade.export_llm(
        ns.path,
        keys=keys,
        unit_ids=units,
        max_chars=ns.max_chars,
    )
    if ns.output and payload.get("ok") and payload.get("markdown") is not None:
        Path(ns.output).write_text(str(payload["markdown"]), encoding="utf-8")
        payload = {**payload, "written": str(Path(ns.output).resolve())}
    return _print(payload)


def cmd_locate(ns: argparse.Namespace) -> int:
    char = None
    if ns.char:
        parts = [p.strip() for p in str(ns.char).split(",")]
        if len(parts) != 2:
            return _print({"ok": False, "error": "char must be start,end"}, err=True)
        try:
            char = [int(parts[0]), int(parts[1])]
        except ValueError:
            return _print({"ok": False, "error": "char must be start,end"}, err=True)
    return _print(
        obs_facade.locate(
            ns.path,
            exact=ns.exact,
            prefix=ns.prefix or "",
            suffix=ns.suffix or "",
            page=ns.page,
            char=char,
            clause_key=ns.clause_key,
            slot_id=ns.slot_id,
            block_id=ns.block_id,
        )
    )


def cmd_clause(ns: argparse.Namespace) -> int:
    return _print(obs_facade.clause(ns.path, ns.key))


def cmd_unit(ns: argparse.Namespace) -> int:
    return _print(obs_facade.unit(ns.path, ns.id))


def cmd_models(ns: argparse.Namespace) -> int:
    return _print(obs_facade.models(ns.path))


def cmd_model_io(ns: argparse.Namespace) -> int:
    return _print(
        obs_facade.model_io(
            ns.path,
            unit_id=ns.unit_id or "",
            task=ns.task or "",
            attempt=str(ns.attempt) if ns.attempt is not None else "",
        )
    )


def cmd_spans(ns: argparse.Namespace) -> int:
    return _print(obs_facade.spans(ns.path))


def cmd_events(ns: argparse.Namespace) -> int:
    return _print(obs_facade.events(ns.path))


def cmd_package(ns: argparse.Namespace) -> int:
    return _print(obs_facade.package_summary(ns.path))


def cmd_run_summary(ns: argparse.Namespace) -> int:
    return _print(obs_facade.run_summary(ns.path))


def cmd_runs(ns: argparse.Namespace) -> int:
    return _print(obs_facade.runs_list(ns.out))


def cmd_history(ns: argparse.Namespace) -> int:
    return _print(obs_facade.history_list(ns.out, limit=ns.limit, offset=ns.offset))


def cmd_settings_show(ns: argparse.Namespace) -> int:
    if ns.base_url:
        try:
            return _print(ObserveClient(ns.base_url).settings())
        except (ObserveClientError, OSError, ValueError) as exc:
            return _print({"ok": False, "error": str(exc)}, err=True)
    if not ns.out:
        return _print({"ok": False, "error": "--out required unless --base-url is set"}, err=True)
    return _print(obs_facade.settings_show(ns.out))


def cmd_settings_set(ns: argparse.Namespace) -> int:
    try:
        provider_urls = _parse_provider_urls(ns.provider_url)
        provider_groups = _parse_provider_keys(getattr(ns, "provider_key", None))
    except ValueError as exc:
        return _print({"ok": False, "error": str(exc)}, err=True)

    kwargs: dict[str, Any] = {}
    if ns.profile is not None:
        kwargs["profile"] = ns.profile
    if ns.models_enabled is not None:
        kwargs["models_enabled"] = ns.models_enabled
    if provider_urls:
        kwargs["provider_urls"] = provider_urls
    if provider_groups:
        kwargs["provider_groups"] = provider_groups

    if ns.base_url:
        try:
            return _print(ObserveClient(ns.base_url).update_settings(**kwargs))
        except (ObserveClientError, OSError, ValueError) as exc:
            payload = getattr(exc, "payload", None)
            if isinstance(payload, dict):
                return _print(payload, err=True)
            return _print({"ok": False, "error": str(exc)}, err=True)
    if not ns.out:
        return _print({"ok": False, "error": "--out required unless --base-url is set"}, err=True)
    return _print(obs_facade.settings_update(ns.out, **kwargs))


def cmd_call(ns: argparse.Namespace) -> int:
    client = ObserveClient(ns.base_url)
    headers: dict[str, str] = {}
    body: bytes | None = None
    if ns.json is not None:
        body = ns.json.encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    elif ns.file:
        # Multipart single file as field "file"
        try:
            return _print(client.post_multipart(ns.path, [("file", Path(ns.file))]))
        except (ObserveClientError, OSError, ValueError) as exc:
            payload = getattr(exc, "payload", None)
            if isinstance(payload, dict):
                return _print(payload, err=True)
            return _print({"ok": False, "error": str(exc)}, err=True)
    try:
        status, data = client.request(ns.method, ns.path, body=body, headers=headers or None)
    except (OSError, ValueError) as exc:
        return _print({"ok": False, "error": str(exc)}, err=True)
    if not isinstance(data, dict):
        data = {"ok": status < 400, "data": data}
    else:
        data = dict(data)
        data.setdefault("ok", status < 400)
    data["_http_status"] = status
    return _print(data, err=status >= 400 or data.get("ok") is False)


def cmd_jobs(ns: argparse.Namespace) -> int:
    try:
        return _print(ObserveClient(ns.base_url).jobs())
    except (ObserveClientError, OSError, ValueError) as exc:
        return _print({"ok": False, "error": str(exc)}, err=True)


def cmd_active_run(ns: argparse.Namespace) -> int:
    try:
        return _print(ObserveClient(ns.base_url).set_active_run(ns.rel))
    except (ObserveClientError, OSError, ValueError) as exc:
        payload = getattr(exc, "payload", None)
        if isinstance(payload, dict):
            return _print(payload, err=True)
        return _print({"ok": False, "error": str(exc)}, err=True)


def cmd_pack(ns: argparse.Namespace) -> int:
    try:
        return _print(ObserveClient(ns.base_url).pack(list(ns.files)))
    except (ObserveClientError, OSError, ValueError) as exc:
        payload = getattr(exc, "payload", None)
        if isinstance(payload, dict):
            return _print(payload, err=True)
        return _print({"ok": False, "error": str(exc)}, err=True)


def cmd_open_file(ns: argparse.Namespace) -> int:
    try:
        return _print(ObserveClient(ns.base_url).open_file(ns.file))
    except (ObserveClientError, OSError, ValueError) as exc:
        payload = getattr(exc, "payload", None)
        if isinstance(payload, dict):
            return _print(payload, err=True)
        return _print({"ok": False, "error": str(exc)}, err=True)


def register_observe_commands(obs_sub: argparse._SubParsersAction[Any]) -> None:
    """Attach offline + session observe subcommands to ``observe`` parser."""

    def add_path(p: argparse.ArgumentParser) -> None:
        p.add_argument("path", help="run output directory (contains contract-package.json)")

    p_search = obs_sub.add_parser("search", help="full-text search package entities")
    add_path(p_search)
    p_search.add_argument("-q", "--q", required=True, help="query string")
    p_search.add_argument("--limit", type=int, default=80)
    p_search.set_defaults(func=cmd_search)

    p_content = obs_sub.add_parser("content", help="list package content by kind")
    add_path(p_content)
    p_content.add_argument(
        "--kind",
        default="clauses",
        choices=("clauses", "slots", "units", "tables", "relations", "blocks"),
    )
    p_content.add_argument("--as", dest="as_view", default=None, help="relations projection: graph")
    p_content.add_argument("--q", default=None)
    p_content.add_argument("--offset", type=int, default=0)
    p_content.add_argument("--limit", type=int, default=50)
    p_content.set_defaults(func=cmd_content)

    p_export = obs_sub.add_parser("export-llm", help="export markdown context for downstream LLM")
    add_path(p_export)
    p_export.add_argument("--keys", default=None, help="comma-separated clause keys")
    p_export.add_argument("--units", default=None, help="comma-separated unit ids")
    p_export.add_argument("--max-chars", type=int, default=12000)
    p_export.add_argument("-o", "--output", default=None, help="write markdown to file")
    p_export.set_defaults(func=cmd_export_llm)

    p_locate = obs_sub.add_parser("locate", help="locate a passage with hard + soft anchors")
    add_path(p_locate)
    p_locate.add_argument("--exact", default=None, help="exact quote text")
    p_locate.add_argument("--prefix", default="", help="preceding context")
    p_locate.add_argument("--suffix", default="", help="following context")
    p_locate.add_argument("--page", type=int, default=None, help="1-based page filter")
    p_locate.add_argument("--char", default=None, help="package char span start,end")
    p_locate.add_argument("--clause-key", default=None)
    p_locate.add_argument("--slot-id", default=None)
    p_locate.add_argument("--block-id", default=None)
    p_locate.set_defaults(func=cmd_locate)

    p_clause = obs_sub.add_parser("clause", help="get one clause by key/uid")
    add_path(p_clause)
    p_clause.add_argument("--key", required=True)
    p_clause.set_defaults(func=cmd_clause)

    p_unit = obs_sub.add_parser("unit", help="get one unit (with clause texts)")
    add_path(p_unit)
    p_unit.add_argument("--id", required=True)
    p_unit.set_defaults(func=cmd_unit)

    p_models = obs_sub.add_parser("model-runs", help="list model-run rows for a run dir")
    add_path(p_models)
    p_models.set_defaults(func=cmd_models)

    p_mio = obs_sub.add_parser("model-io", help="load prompt/response for a model run")
    add_path(p_mio)
    p_mio.add_argument("--unit-id", default="")
    p_mio.add_argument("--task", default="")
    p_mio.add_argument("--attempt", default=None)
    p_mio.set_defaults(func=cmd_model_io)

    p_spans = obs_sub.add_parser("spans", help="build timeline spans from events.jsonl")
    add_path(p_spans)
    p_spans.set_defaults(func=cmd_spans)

    p_events = obs_sub.add_parser("events", help="load trace/events.jsonl")
    add_path(p_events)
    p_events.set_defaults(func=cmd_events)

    p_pkg = obs_sub.add_parser("package", help="package summary for a run dir")
    add_path(p_pkg)
    p_pkg.set_defaults(func=cmd_package)

    p_run = obs_sub.add_parser("summary", help="run/trace summary for a run dir")
    add_path(p_run)
    p_run.set_defaults(func=cmd_run_summary)

    p_runs = obs_sub.add_parser("runs", help="discover runs under output root")
    p_runs.add_argument("--out", required=True, help="fixed output root")
    p_runs.set_defaults(func=cmd_runs)

    p_hist = obs_sub.add_parser("history", help="list SQLite run history under out root")
    p_hist.add_argument("--out", required=True, help="fixed output root")
    p_hist.add_argument("--limit", type=int, default=50)
    p_hist.add_argument("--offset", type=int, default=0)
    p_hist.set_defaults(func=cmd_history)

    p_settings = obs_sub.add_parser("settings", help="show/update observe UI settings")
    set_sub = p_settings.add_subparsers(dest="settings_cmd", required=True)
    p_show = set_sub.add_parser("show", help="show settings (file or live server)")
    p_show.add_argument("--out", default=None, help="output root for _observe_ui.json")
    p_show.add_argument(
        "--base-url",
        default=None,
        help="live observe ui base URL (e.g. http://127.0.0.1:8765)",
    )
    p_show.set_defaults(func=cmd_settings_show)
    p_set = set_sub.add_parser("set", help="update settings (file or live server)")
    p_set.add_argument("--out", default=None, help="output root for _observe_ui.json")
    p_set.add_argument("--base-url", default=None, help="live observe ui base URL")
    p_set.add_argument("--profile", default=None, help="profile name or empty string to clear")
    p_set.add_argument(
        "--models-enabled",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="allow auto model escalation (parse.models=auto) for subsequent packs",
    )
    p_set.add_argument(
        "--provider-url",
        action="append",
        default=[],
        help="provider override name=URL (repeatable; empty URL clears)",
    )
    p_set.add_argument(
        "--provider-key",
        action="append",
        default=[],
        help="provider API key name=KEY (repeatable; stored in _observe_ui.json; empty KEY clears)",
    )
    p_set.set_defaults(func=cmd_settings_set)

    # Session (requires observe ui)
    p_call = obs_sub.add_parser("call", help="raw HTTP call to a running observe ui")
    p_call.add_argument("method", help="GET|PUT|POST")
    p_call.add_argument("path", help="API path e.g. /api/jobs")
    p_call.add_argument("--base-url", default="http://127.0.0.1:8765")
    p_call.add_argument("--json", default=None, help="JSON request body string")
    p_call.add_argument("--file", default=None, help="multipart file field for POST")
    p_call.set_defaults(func=cmd_call)

    p_jobs = obs_sub.add_parser("jobs", help="list pack jobs on running observe ui")
    p_jobs.add_argument("--base-url", default="http://127.0.0.1:8765")
    p_jobs.set_defaults(func=cmd_jobs)

    p_active = obs_sub.add_parser("active-run", help="set active run on running observe ui")
    p_active.add_argument("rel", help="run rel under out root (empty for root)")
    p_active.add_argument("--base-url", default="http://127.0.0.1:8765")
    p_active.set_defaults(func=cmd_active_run)

    p_pack = obs_sub.add_parser("pack", help="upload+enqueue pack on running observe ui")
    p_pack.add_argument("files", nargs="+", help="local document paths")
    p_pack.add_argument("--base-url", default="http://127.0.0.1:8765")
    p_pack.set_defaults(func=cmd_pack)

    p_open = obs_sub.add_parser("open-file", help="stage+open a file via running observe ui")
    p_open.add_argument("file", help="local file path")
    p_open.add_argument("--base-url", default="http://127.0.0.1:8765")
    p_open.set_defaults(func=cmd_open_file)
