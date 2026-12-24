"""Canonical agent tool definitions (shared by OpenAI tools + MCP)."""

from __future__ import annotations

from typing import Any

TOOL_NAMES: tuple[str, ...] = (
    "parse_contract",
    "search_contract",
    "get_clause",
    "get_unit",
    "export_context",
    "locate_anchor",
)

_SCOPE_NOTE = (
    "Returns structural facts only (what is in the contract, where, how certain). "
    "Does not judge quality or give advice."
)


def tool_definitions() -> list[dict[str, Any]]:
    """Return tool defs: name, description, parameters (JSON Schema object)."""
    return [
        {
            "name": "parse_contract",
            "description": (
                "Parse a contract file into a Contract Package under the tools out root. "
                "Sets the active run to the new package directory. " + _SCOPE_NOTE
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute or relative path to an existing contract file.",
                    },
                    "profile": {
                        "type": ["string", "null"],
                        "description": "Optional model profile name (e.g. ollama, qwen). Empty uses session default.",
                    },
                    "units": {
                        "type": "boolean",
                        "description": "Build S6 units for downstream context slices (default true).",
                        "default": True,
                    },
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
        {
            "name": "search_contract",
            "description": (
                "Search the active Contract Package for clauses/slots matching a query. "
                + _SCOPE_NOTE
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "q": {"type": "string", "description": "Search query text."},
                    "limit": {
                        "type": "integer",
                        "description": "Max hits to return (default 80).",
                        "minimum": 1,
                        "maximum": 200,
                    },
                },
                "required": ["q"],
                "additionalProperties": False,
            },
        },
        {
            "name": "get_clause",
            "description": (
                "Fetch one clause by key from the active Contract Package. " + _SCOPE_NOTE
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "Clause key (e.g. 1.1)."},
                },
                "required": ["key"],
                "additionalProperties": False,
            },
        },
        {
            "name": "get_unit",
            "description": (
                "Fetch one budgeted unit (with clause texts) by id from the active package. "
                + _SCOPE_NOTE
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Unit id (e.g. u_1)."},
                },
                "required": ["id"],
                "additionalProperties": False,
            },
        },
        {
            "name": "export_context",
            "description": (
                "Export a compact markdown context slice from the active package for a downstream model. "
                + _SCOPE_NOTE
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "keys": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional clause keys to include.",
                    },
                    "unit_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional unit ids to include (preferred over dumping all clauses).",
                    },
                    "max_chars": {
                        "type": "integer",
                        "description": "Character budget for markdown (default 12000).",
                        "minimum": 500,
                        "maximum": 100000,
                    },
                },
                "required": [],
                "additionalProperties": False,
            },
        },
        {
            "name": "locate_anchor",
            "description": (
                "Locate a passage in the active Contract Package with hard anchors "
                "(clause_key / page / char / bbox) plus a soft TextQuote. "
                "Accepts exact quote, clause_key, slot_id, block_id, or char. "
                "Returns status exact|ambiguous|unresolved and renderer-ready hits. "
                "Does not write marks into the source file. " + _SCOPE_NOTE
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "exact": {
                        "type": "string",
                        "description": "Exact quote text to find.",
                    },
                    "prefix": {
                        "type": "string",
                        "description": "Optional preceding context to disambiguate.",
                    },
                    "suffix": {
                        "type": "string",
                        "description": "Optional following context to disambiguate.",
                    },
                    "page": {
                        "type": ["integer", "null"],
                        "description": "Optional 1-based page filter.",
                        "minimum": 1,
                    },
                    "char": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "minItems": 2,
                        "maxItems": 2,
                        "description": "Optional package text span [start, end).",
                    },
                    "clause_key": {
                        "type": ["string", "null"],
                        "description": "Clause key; may be used alone or to restrict search.",
                    },
                    "slot_id": {
                        "type": ["string", "null"],
                        "description": "Slot id to locate a extracted field.",
                    },
                    "block_id": {
                        "type": ["string", "null"],
                        "description": "Block id to locate a layout block.",
                    },
                },
                "required": [],
                "additionalProperties": False,
            },
        },
    ]
