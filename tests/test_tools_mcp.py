"""Optional MCP adapter tests (skipped when mcp extra is absent)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from mcp.types import CallToolRequest, CallToolRequestParams, ListToolsRequest

from contractpack.tools.mcp_server import SessionHolder, build_server
from contractpack.tools.schemas import TOOL_NAMES
from contractpack.tools.session import ToolSession


def _write_pkg(tmp: Path) -> Path:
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
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "contract-package.json").write_text(json.dumps(pkg), encoding="utf-8")
    return tmp


def test_mcp_list_and_call_search(tmp_path: Path) -> None:
    out = _write_pkg(tmp_path / "run")
    holder = SessionHolder(session=ToolSession(out_root=out))
    server = build_server(holder)
    assert server.name == "contractpack"

    async def _run() -> None:
        list_handler = server.request_handlers[ListToolsRequest]
        listed = await list_handler(ListToolsRequest())
        tools = listed.root.tools
        assert [t.name for t in tools] == list(TOOL_NAMES)

        call_handler = server.request_handlers[CallToolRequest]
        called = await call_handler(
            CallToolRequest(
                params=CallToolRequestParams(name="search_contract", arguments={"q": "30%"})
            )
        )
        assert called.root.isError is False
        payload = json.loads(called.root.content[0].text)
        assert payload["ok"] is True
        assert payload["count"] >= 1

    asyncio.run(_run())
