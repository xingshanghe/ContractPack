"""Package-local locate_anchor / resolve_anchor."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from contractpack.anchors.resolve import resolve_anchor
from contractpack.engine import Engine
from contractpack.tools.handlers import invoke
from contractpack.tools.session import ToolSession

FIXTURES = Path(__file__).parent / "fixtures"


def _sample_pkg() -> dict:
    eng = Engine.from_config(no_model=True)
    eng.settings = replace(
        eng.settings,
        route=replace(eng.settings.route, pdf_geometry="off"),
    )
    parsed = eng.parse(FIXTURES / "sample.docx")
    return eng.package(parsed, units=False)


def test_resolve_exact_and_unresolved() -> None:
    pkg = _sample_pkg()
    clauses = pkg.get("clauses") or []
    assert clauses
    text = str(clauses[0].get("text") or "")
    assert len(text) >= 4
    snippet = text[: min(12, len(text))]
    ok = resolve_anchor(pkg, exact=snippet)
    assert ok.status in {"exact", "ambiguous"}
    assert ok.hits
    miss = resolve_anchor(pkg, exact="___no_such_quote_zzz___")
    assert miss.status == "unresolved"
    assert miss.hits == []


def test_resolve_uses_span_that_contains_the_quote() -> None:
    pkg = {
        "clauses": [
            {
                "key": "3.2",
                "text": "3.2 付款\n验收后三十日内支付。",
                "spans": [
                    {"page": 1, "char": [0, 6]},
                    {"page": 2, "char": [7, 16]},
                ],
            }
        ],
        "blocks": [],
        "slots": [],
    }
    result = resolve_anchor(pkg, exact="验收后三十日内")
    assert result.hits
    hit = result.hits[0]
    assert hit.page == 2
    assert hit.char == [7, 14]


def test_resolve_ambiguous_without_silent_pick() -> None:
    pkg = {
        "clauses": [
            {
                "key": "1",
                "text": "付款 条款甲 付款",
                "spans": [{"page": 1, "char": [0, 10]}],
            },
        ],
        "blocks": [],
        "slots": [],
    }
    result = resolve_anchor(pkg, exact="付款")
    assert result.status == "ambiguous"
    assert len(result.hits) >= 2


def test_locate_anchor_tool(tmp_path: Path) -> None:
    eng = Engine.from_config(no_model=True)
    eng.settings = replace(
        eng.settings,
        route=replace(eng.settings.route, pdf_geometry="off"),
    )
    out = tmp_path / "out"
    out.mkdir()
    parsed = eng.parse(FIXTURES / "sample.docx")
    pkg = eng.package(parsed, units=False)
    (out / "contract-package.json").write_text(
        __import__("json").dumps(pkg, ensure_ascii=False),
        encoding="utf-8",
    )
    session = ToolSession(out_root=tmp_path, active_run="out", no_model=True)
    clauses = pkg.get("clauses") or []
    snippet = str(clauses[0]["text"])[:8]
    payload, _ = invoke("locate_anchor", {"exact": snippet}, session)
    assert payload["ok"] is True
    assert payload["status"] in {"exact", "ambiguous"}
    assert payload["count"] >= 1
