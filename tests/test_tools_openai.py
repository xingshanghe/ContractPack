"""OpenAI / Ollama tools adapter."""

from __future__ import annotations

import json
from pathlib import Path

from contractpack.tools.openai_tools import as_openai_tools, dispatch_tool_call
from contractpack.tools.schemas import TOOL_NAMES
from contractpack.tools.session import ToolSession


def test_as_openai_tools_shape() -> None:
    tools = as_openai_tools()
    assert len(tools) == len(TOOL_NAMES)
    for item, name in zip(tools, TOOL_NAMES, strict=True):
        assert item["type"] == "function"
        assert item["function"]["name"] == name
        assert item["function"]["description"]
        assert item["function"]["parameters"]["type"] == "object"


def test_dispatch_tool_call_with_json_arguments(tmp_path: Path) -> None:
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
    session = ToolSession(out_root=out)
    payload, _ = dispatch_tool_call(
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "search_contract", "arguments": json.dumps({"q": "30%"})},
        },
        session,
    )
    assert payload["ok"] is True
    assert payload["count"] >= 1


def test_dispatch_invalid_arguments_json(tmp_path: Path) -> None:
    session = ToolSession(out_root=tmp_path)
    payload, new_s = dispatch_tool_call(
        {"function": {"name": "search_contract", "arguments": "{not-json"}},
        session,
    )
    assert payload["ok"] is False
    assert "JSON" in payload["error"]
    assert new_s is None
