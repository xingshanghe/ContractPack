"""Agent-facing tool layer (shared handlers + OpenAI/MCP adapters)."""

from contractpack.tools.handlers import invoke
from contractpack.tools.openai_tools import as_openai_tools, dispatch_tool_call
from contractpack.tools.schemas import TOOL_NAMES, tool_definitions
from contractpack.tools.session import ToolSession, no_package_error

__all__ = [
    "TOOL_NAMES",
    "ToolSession",
    "as_openai_tools",
    "dispatch_tool_call",
    "invoke",
    "no_package_error",
    "tool_definitions",
]
