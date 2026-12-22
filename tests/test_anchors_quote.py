"""TextQuote soft-anchor derivation and package span enrichment."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from contractpack.anchors.quote import enrich_span, quote_from_region
from contractpack.engine import Engine
from contractpack.schema_util import validate_package

FIXTURES = Path(__file__).parent / "fixtures"


def test_quote_from_region_truncates_and_adds_context() -> None:
    text = "AAA前缀付款期限为验收后三十日内BBB后缀额外文字"
    start = text.index("付款")
    end = start + len("付款期限为验收后三十日内")
    q = quote_from_region(text, start, end, exact_max=8, ctx_max=4)
    assert q is not None
    assert q["exact"] == "付款期限为验收后"  # exact_max=8 codepoints
    assert q["prefix"].endswith("缀")
    assert q["suffix"].startswith("BBB")


def test_quote_from_region_empty() -> None:
    assert quote_from_region("   ", 0, 3) is None


def test_enrich_span_adds_quote_and_coord_space() -> None:
    span = enrich_span(
        {"page": 1, "char": [0, 5], "bbox": [1.0, 2.0, 3.0, 4.0]},
        text="hello world",
        start=0,
        end=5,
    )
    assert span["quote"]["exact"] == "hello"
    assert span["coord_space"] == "pdf_user_space"
    assert "bbox" in span


def test_docx_package_clause_spans_have_quote() -> None:
    eng = Engine.from_config(no_model=True)
    eng.settings = replace(
        eng.settings,
        route=replace(eng.settings.route, pdf_geometry="off"),
    )
    parsed = eng.parse(FIXTURES / "sample.docx")
    pkg = eng.package(parsed, units=False)
    eng.verify(pkg)
    assert validate_package(pkg) == []
    assert pkg["run"]["versions"].get("anchor") == "a0.1.0"
    clauses = pkg.get("clauses") or []
    assert clauses
    quoted = 0
    for c in clauses:
        for sp in c.get("spans") or []:
            if sp.get("quote", {}).get("exact"):
                quoted += 1
    assert quoted >= 1


def test_slots_carry_quote() -> None:
    eng = Engine.from_config(no_model=True)
    eng.settings = replace(
        eng.settings,
        route=replace(eng.settings.route, pdf_geometry="off"),
    )
    parsed = eng.parse(FIXTURES / "sample.docx")
    pkg = eng.package(parsed, units=False)
    slots = pkg.get("slots") or []
    if not slots:
        return
    with_quote = [s for s in slots if (s.get("span") or {}).get("quote")]
    assert with_quote
