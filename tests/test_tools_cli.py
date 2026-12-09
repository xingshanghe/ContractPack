"""CLI: contractpack tools schemas|session|call."""

from __future__ import annotations

import json
from pathlib import Path

from contractpack.cli import main


def test_tools_schemas_openai(capsys) -> None:
    code = main(["tools", "schemas"])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, list)
    assert data[0]["type"] == "function"
    assert data[0]["function"]["name"] == "parse_contract"


def test_tools_session_no_package(tmp_path: Path, capsys) -> None:
    code = main(["tools", "session", "--out", str(tmp_path)])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True
    assert data["has_package"] is False


def test_tools_call_search(tmp_path: Path, capsys) -> None:
    pkg = {
        "package_id": "pkg_x",
        "package_hash": "a" * 64,
        "document": {"source": "t.docx", "format": "docx", "pages": 1, "quality": {"tier": "A"}},
        "run": {"run_id": "run_x"},
        "blocks": [],
        "clauses": [
            {"key": "1.1", "number": "1.1", "title": "付款", "text": "支付30%", "type": "payment"}
        ],
        "slots": [],
        "units": [],
        "tables": [],
        "relations": [],
        "ledger": {},
    }
    out = tmp_path / "run"
    out.mkdir()
    (out / "contract-package.json").write_text(json.dumps(pkg), encoding="utf-8")
    code = main(
        [
            "tools",
            "call",
            "search_contract",
            "--out",
            str(out),
            "--args",
            json.dumps({"q": "30%"}),
        ]
    )
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True
    assert data["count"] >= 1


def test_tools_call_unknown_exits_1(tmp_path: Path, capsys) -> None:
    code = main(["tools", "call", "nope", "--out", str(tmp_path), "--args", "{}"])
    assert code == 1
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False


def test_mcp_serve_missing_extra_exits_2(tmp_path: Path, capsys, monkeypatch) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "mcp" or name.startswith("mcp."):
            raise ImportError("mocked missing mcp")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    code = main(["mcp", "serve", "--out", str(tmp_path)])
    assert code == 2
    err = capsys.readouterr().err
    data = json.loads(err)
    assert data["ok"] is False
    assert "contractpack[mcp]" in data["error"]
