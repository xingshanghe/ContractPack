"""Canonical agent tool schemas — SCOPE-safe whitelist."""

from __future__ import annotations

from contractpack.tools.schemas import TOOL_NAMES, tool_definitions

_FORBIDDEN = (
    "review",
    "score",
    "draft",
    "risk",
    "finding",
    "opinion",
    "compare",
    "recommend",
    "violation",
    "rank",
)


def test_tool_names_whitelist() -> None:
    assert TOOL_NAMES == (
        "parse_contract",
        "search_contract",
        "get_clause",
        "get_unit",
        "export_context",
        "locate_anchor",
    )
    defs = tool_definitions()
    assert [d["name"] for d in defs] == list(TOOL_NAMES)


def test_each_tool_has_json_schema_params() -> None:
    for d in tool_definitions():
        assert d["description"]
        params = d["parameters"]
        assert params["type"] == "object"
        assert "properties" in params
        assert isinstance(params.get("required", []), list)


def test_descriptions_avoid_scope_forbidden_tokens() -> None:
    blob = " ".join(f"{d['name']} {d['description']}".lower() for d in tool_definitions())
    for token in _FORBIDDEN:
        assert token not in blob, f"forbidden token {token!r} in tool schemas"


def test_parse_contract_requires_path() -> None:
    parse = next(d for d in tool_definitions() if d["name"] == "parse_contract")
    assert "path" in parse["parameters"]["required"]
