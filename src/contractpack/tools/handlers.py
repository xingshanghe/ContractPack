"""Protocol-agnostic tool invoke over observe facade + run_to_dir."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Callable

from contractpack.observe import facade as obs_facade
from contractpack.observe.run_layout import make_run_out_rel
from contractpack.tools.schemas import TOOL_NAMES
from contractpack.tools.session import ToolSession, no_package_error

RunToDir = Callable[..., dict[str, Any]]


def _require_package(session: ToolSession) -> tuple[Path | None, dict[str, Any] | None]:
    pkg_dir = session.resolve_package_dir()
    if pkg_dir is None:
        return None, no_package_error()
    return pkg_dir, None


def _parse_contract(
    args: dict[str, Any],
    session: ToolSession,
    *,
    run_to_dir: RunToDir,
) -> tuple[dict[str, Any], ToolSession | None]:
    raw_path = str(args.get("path") or "").strip()
    if not raw_path:
        return {"ok": False, "error": "path is required"}, None
    source = Path(raw_path).expanduser()
    if not source.is_file():
        return {"ok": False, "error": f"file not found: {raw_path}"}, None

    session = session.ensure_out_root()
    job_id = uuid.uuid4().hex[:12]
    out_rel = make_run_out_rel(source.name, job_id)
    out_path = session.out_root / out_rel
    out_path.mkdir(parents=True, exist_ok=False)

    profile = args.get("profile", None)
    if profile is None:
        profile = session.profile
    elif isinstance(profile, str):
        profile = profile.strip() or None
    else:
        profile = None

    units = args.get("units", True)
    if not isinstance(units, bool):
        units = bool(units)

    sets = list(session.sets) if session.sets else None
    pkg = run_to_dir(
        source,
        out_path,
        units=units,
        config=session.config,
        profile=profile,
        sets=sets,
        no_model=session.no_model,
        record_history=True,
    )
    new_session = session.with_active_run(out_rel)
    if profile != session.profile:
        new_session = new_session.with_profile(profile)

    summary = obs_facade.package_summary(out_path, active_run=out_rel)
    if not summary.get("ok"):
        # Package write succeeded if run_to_dir returned; synthesize minimal ok.
        summary = {
            "ok": True,
            "active_run": out_rel,
            "package_id": pkg.get("package_id"),
            "run_id": (pkg.get("run") or {}).get("run_id"),
            "out": str(out_path / "contract-package.json"),
        }
    else:
        summary = {
            **summary,
            "out": str(out_path / "contract-package.json"),
            "active_run": out_rel,
        }
    return summary, new_session


def _search_contract(args: dict[str, Any], session: ToolSession) -> tuple[dict[str, Any], None]:
    pkg_dir, err = _require_package(session)
    if err:
        return err, None
    q = str(args.get("q") or "").strip()
    if not q:
        return {"ok": False, "error": "q is required"}, None
    limit = args.get("limit", 80)
    try:
        limit_i = int(limit)
    except (TypeError, ValueError):
        return {"ok": False, "error": "limit must be an integer"}, None
    return obs_facade.search(pkg_dir, q, limit=limit_i), None  # type: ignore[arg-type]


def _get_clause(args: dict[str, Any], session: ToolSession) -> tuple[dict[str, Any], None]:
    pkg_dir, err = _require_package(session)
    if err:
        return err, None
    key = str(args.get("key") or "").strip()
    if not key:
        return {"ok": False, "error": "key is required"}, None
    return obs_facade.clause(pkg_dir, key), None  # type: ignore[arg-type]


def _get_unit(args: dict[str, Any], session: ToolSession) -> tuple[dict[str, Any], None]:
    pkg_dir, err = _require_package(session)
    if err:
        return err, None
    unit_id = str(args.get("id") or "").strip()
    if not unit_id:
        return {"ok": False, "error": "id is required"}, None
    return obs_facade.unit(pkg_dir, unit_id), None  # type: ignore[arg-type]


def _export_context(args: dict[str, Any], session: ToolSession) -> tuple[dict[str, Any], None]:
    pkg_dir, err = _require_package(session)
    if err:
        return err, None
    keys = args.get("keys")
    unit_ids = args.get("unit_ids")
    if keys is not None and not isinstance(keys, list):
        return {"ok": False, "error": "keys must be an array of strings"}, None
    if unit_ids is not None and not isinstance(unit_ids, list):
        return {"ok": False, "error": "unit_ids must be an array of strings"}, None
    max_chars = args.get("max_chars", 12000)
    try:
        max_chars_i = int(max_chars)
    except (TypeError, ValueError):
        return {"ok": False, "error": "max_chars must be an integer"}, None
    return (
        obs_facade.export_llm(
            pkg_dir,  # type: ignore[arg-type]
            keys=[str(k) for k in keys] if keys is not None else None,
            unit_ids=[str(u) for u in unit_ids] if unit_ids is not None else None,
            max_chars=max_chars_i,
        ),
        None,
    )


def _locate_anchor(args: dict[str, Any], session: ToolSession) -> tuple[dict[str, Any], None]:
    pkg_dir, err = _require_package(session)
    if err:
        return err, None
    from contractpack.observe import facade as obs_facade

    parsed, err = _parse_locate_args(args)
    if err:
        return err, None
    return obs_facade.locate(pkg_dir, **parsed), None  # type: ignore[arg-type]


def _parse_locate_args(args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    exact = args.get("exact")
    if exact is not None and not isinstance(exact, str):
        return {}, {"ok": False, "error": "exact must be a string"}
    prefix = str(args.get("prefix") or "")
    suffix = str(args.get("suffix") or "")
    clause_key = args.get("clause_key")
    slot_id = args.get("slot_id")
    block_id = args.get("block_id")
    for name, value in (("clause_key", clause_key), ("slot_id", slot_id), ("block_id", block_id)):
        if value is not None and not isinstance(value, str):
            return {}, {"ok": False, "error": f"{name} must be a string"}
    page = args.get("page")
    page_i: int | None = None
    if page is not None and page != "":
        try:
            page_i = int(page)
        except (TypeError, ValueError):
            return {}, {"ok": False, "error": "page must be an integer"}
        if page_i < 1:
            return {}, {"ok": False, "error": "page must be >= 1"}
    char = args.get("char")
    char_list: list[int] | None = None
    if char is not None:
        if not (isinstance(char, (list, tuple)) and len(char) == 2):
            return {}, {"ok": False, "error": "char must be [start, end]"}
        try:
            char_list = [int(char[0]), int(char[1])]
        except (TypeError, ValueError):
            return {}, {"ok": False, "error": "char must be [start, end]"}
    return {
        "exact": exact.strip() if isinstance(exact, str) and exact.strip() else None,
        "prefix": prefix,
        "suffix": suffix,
        "page": page_i,
        "char": char_list,
        "clause_key": clause_key.strip() if isinstance(clause_key, str) and clause_key.strip() else None,
        "slot_id": slot_id.strip() if isinstance(slot_id, str) and slot_id.strip() else None,
        "block_id": block_id.strip() if isinstance(block_id, str) and block_id.strip() else None,
    }, None


def invoke(
    name: str,
    arguments: dict[str, Any] | None,
    session: ToolSession,
    *,
    run_to_dir: RunToDir | None = None,
) -> tuple[dict[str, Any], ToolSession | None]:
    """Dispatch a tool by name. Returns ``(payload, new_session_or_None)``."""
    tool = (name or "").strip()
    args = dict(arguments or {})
    if tool not in TOOL_NAMES:
        return {"ok": False, "error": f"unknown tool: {name!r}"}, None

    if tool == "parse_contract":
        if run_to_dir is None:
            from contractpack.engine import run_to_dir as _run_to_dir

            run_to_dir = _run_to_dir
        return _parse_contract(args, session, run_to_dir=run_to_dir)
    if tool == "search_contract":
        return _search_contract(args, session)
    if tool == "get_clause":
        return _get_clause(args, session)
    if tool == "get_unit":
        return _get_unit(args, session)
    if tool == "export_context":
        return _export_context(args, session)
    if tool == "locate_anchor":
        return _locate_anchor(args, session)
    return {"ok": False, "error": f"unknown tool: {name!r}"}, None
