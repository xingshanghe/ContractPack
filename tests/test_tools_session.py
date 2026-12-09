"""ToolSession binding and path resolution."""

from __future__ import annotations

import json
from pathlib import Path

from contractpack.tools.session import ToolSession, no_package_error


def _write_pkg(tmp: Path) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "contract-package.json").write_text(
        json.dumps({"package_id": "pkg_x"}, ensure_ascii=False),
        encoding="utf-8",
    )
    return tmp


def test_resolve_package_dir_uses_active_run(tmp_path: Path) -> None:
    dated = tmp_path / "2026-12-08" / "doc" / "abc"
    _write_pkg(dated)
    session = ToolSession(out_root=tmp_path, active_run="2026-12-08/doc/abc")
    assert session.resolve_package_dir() == dated.resolve()


def test_resolve_package_dir_falls_back_to_root_package(tmp_path: Path) -> None:
    _write_pkg(tmp_path)
    session = ToolSession(out_root=tmp_path, active_run="")
    assert session.resolve_package_dir() == tmp_path.resolve()


def test_resolve_package_dir_none_without_package(tmp_path: Path) -> None:
    session = ToolSession(out_root=tmp_path, active_run="")
    assert session.resolve_package_dir() is None


def test_resolve_rejects_path_escape(tmp_path: Path) -> None:
    session = ToolSession(out_root=tmp_path, active_run="../outside")
    assert session.resolve_package_dir() is None


def test_with_active_run_is_immutable(tmp_path: Path) -> None:
    session = ToolSession(out_root=tmp_path, active_run="", profile="qwen")
    updated = session.with_active_run("2026-12-08/doc/abc")
    assert session.active_run == ""
    assert updated.active_run == "2026-12-08/doc/abc"
    assert updated.profile == "qwen"
    assert updated.out_root == session.out_root


def test_ensure_out_root_creates(tmp_path: Path) -> None:
    root = tmp_path / "workspace" / "output"
    session = ToolSession(out_root=root)
    ensured = session.ensure_out_root()
    assert ensured.out_root.is_dir()
    assert ensured.out_root == root.resolve()
    assert session.out_root == root  # original unchanged


def test_no_package_error_shape() -> None:
    err = no_package_error()
    assert err["ok"] is False
    assert "parse_contract" in err["error"]
