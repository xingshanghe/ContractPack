"""Agent tool handlers over facade / run_to_dir."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contractpack.tools.handlers import invoke
from contractpack.tools.session import ToolSession


def _pkg() -> dict[str, Any]:
    return {
        "package_id": "pkg_x",
        "package_hash": "a" * 64,
        "document": {"source": "t.docx", "format": "docx", "pages": 1, "quality": {"tier": "A"}},
        "run": {"run_id": "run_x", "model_runs": []},
        "blocks": [],
        "clauses": [
            {
                "key": "1.1",
                "number": "1.1",
                "title": "付款",
                "text": "甲方应支付合同总价的30%",
                "type": "payment",
            }
        ],
        "slots": [],
        "units": [
            {
                "id": "u_1",
                "header": "付款",
                "clauses": ["1.1"],
                "clause_texts": [
                    {"key": "1.1", "text": "甲方应支付合同总价的30%"},
                ],
                "closure": [],
                "closure_status": "closed",
            }
        ],
        "tables": [],
        "relations": [],
        "ledger": {},
    }


def _write_pkg(tmp: Path) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "contract-package.json").write_text(json.dumps(_pkg(), ensure_ascii=False), encoding="utf-8")
    return tmp


def test_unknown_tool(tmp_path: Path) -> None:
    session = ToolSession(out_root=tmp_path)
    payload, new_s = invoke("review_contract", {}, session)
    assert payload["ok"] is False
    assert "unknown" in payload["error"]
    assert new_s is None


def test_search_without_package(tmp_path: Path) -> None:
    session = ToolSession(out_root=tmp_path)
    payload, _ = invoke("search_contract", {"q": "付款"}, session)
    assert payload["ok"] is False
    assert "parse_contract" in payload["error"]


def test_search_clause_unit_export(tmp_path: Path) -> None:
    out = _write_pkg(tmp_path / "run")
    session = ToolSession(out_root=out)
    search, _ = invoke("search_contract", {"q": "30%"}, session)
    assert search["ok"] is True
    assert search["count"] >= 1
    clause, _ = invoke("get_clause", {"key": "1.1"}, session)
    assert clause["ok"] is True
    assert clause["clause"]["key"] == "1.1"
    unit, _ = invoke("get_unit", {"id": "u_1"}, session)
    assert unit["ok"] is True
    exported, _ = invoke("export_context", {"keys": ["1.1"]}, session)
    assert exported["ok"] is True
    assert "30%" in exported["markdown"]


def test_parse_contract_updates_active_run(tmp_path: Path, monkeypatch) -> None:
    src = tmp_path / "合同.txt"
    src.write_text("第一条 付款\n", encoding="utf-8")
    root = tmp_path / "output"
    session = ToolSession(out_root=root, profile=None, no_model=True)

    captured: dict[str, Any] = {}

    def fake_run_to_dir(path, out_dir, **kwargs):
        captured["path"] = Path(path)
        captured["out_dir"] = Path(out_dir)
        captured["kwargs"] = kwargs
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        pkg = _pkg()
        (out / "contract-package.json").write_text(json.dumps(pkg), encoding="utf-8")
        return pkg

    payload, new_session = invoke(
        "parse_contract",
        {"path": str(src), "units": True},
        session,
        run_to_dir=fake_run_to_dir,
    )
    assert payload["ok"] is True
    assert payload["package_id"] == "pkg_x"
    assert payload["active_run"]
    assert new_session is not None
    assert new_session.active_run == payload["active_run"]
    assert session.active_run == ""
    assert captured["path"] == src.resolve() or captured["path"] == src
    assert captured["kwargs"].get("units") is True
    assert captured["kwargs"].get("no_model") is True
    # Layout: YYYY-MM-DD/<stem>/<id>
    parts = payload["active_run"].split("/")
    assert len(parts) == 3
    assert parts[1] == "合同"


def test_parse_missing_file(tmp_path: Path) -> None:
    session = ToolSession(out_root=tmp_path)
    payload, new_s = invoke("parse_contract", {"path": str(tmp_path / "missing.docx")}, session)
    assert payload["ok"] is False
    assert "not found" in payload["error"]
    assert new_s is None
