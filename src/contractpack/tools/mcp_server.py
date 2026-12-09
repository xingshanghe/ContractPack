"""Optional MCP stdio server (requires ``contractpack[mcp]``)."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from contractpack.tools.handlers import invoke
from contractpack.tools.schemas import tool_definitions
from contractpack.tools.session import ToolSession


@dataclass
class SessionHolder:
    """Mutable box holding the current immutable ``ToolSession``."""

    session: ToolSession
    _lock: Any = field(default=None, repr=False)

    def replace(self, session: ToolSession) -> None:
        self.session = session


def build_server(holder: SessionHolder) -> Any:
    """Build an MCP ``Server`` bound to ``holder`` (lazy-imports ``mcp``)."""
    from mcp import types
    from mcp.server import Server

    server = Server("contractpack")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [
            types.Tool(
                name=d["name"],
                description=d["description"],
                inputSchema=d["parameters"],
            )
            for d in tool_definitions()
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict[str, Any] | None) -> list[types.TextContent]:
        payload, new_session = invoke(name, arguments or {}, holder.session)
        if new_session is not None:
            holder.replace(new_session)
            payload = {**payload, "active_run": new_session.active_run}
        text = json.dumps(payload, ensure_ascii=False)
        return [types.TextContent(type="text", text=text)]

    return server


def run_stdio(session: ToolSession) -> int:
    """Block on MCP stdio transport. Returns 0 on clean shutdown."""
    from mcp.server.stdio import stdio_server

    holder = SessionHolder(session=session)
    server = build_server(holder)

    async def _main() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(
                read_stream,
                write_stream,
                server.create_initialization_options(),
            )

    asyncio.run(_main())
    return 0
