"""Optional PDF bbox enrich (pypdfium2)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from contractpack.anchors.pdf_geometry import (
    enrich_blocks_with_pdf_bbox,
    pdfium_available,
    should_enrich_pdf_geometry,
)
from contractpack.engine import Engine

FIXTURES = Path(__file__).parent / "fixtures"


def test_should_enrich_modes() -> None:
    assert should_enrich_pdf_geometry("off") is False
    assert should_enrich_pdf_geometry("on") is True
    assert should_enrich_pdf_geometry("auto") is pdfium_available()


@pytest.mark.skipif(not pdfium_available(), reason="pypdfium2 not installed")
def test_pdf_geometry_enriches_sample_pdf() -> None:
    eng = Engine.from_config(no_model=True)
    eng.settings = replace(
        eng.settings,
        parse=replace(eng.settings.parse, stages=("S0", "S1", "S2")),
        route=replace(eng.settings.route, pdf_geometry="on"),
    )
    parsed = eng.parse(FIXTURES / "sample_text.pdf")
    assert any(b.bbox is not None for b in parsed.blocks) or "pdf_geometry_enriched:0" in parsed.warnings


@pytest.mark.skipif(not pdfium_available(), reason="pypdfium2 not installed")
def test_pdf_geometry_off_keeps_no_bbox_path() -> None:
    eng = Engine.from_config(no_model=True)
    eng.settings = replace(
        eng.settings,
        parse=replace(eng.settings.parse, stages=("S0", "S1", "S2")),
        route=replace(eng.settings.route, pdf_geometry="off"),
    )
    parsed = eng.parse(FIXTURES / "sample_text.pdf")
    assert all(b.bbox is None for b in parsed.blocks)
    assert not any(str(w).startswith("pdf_geometry_enriched:") for w in parsed.warnings)


def test_enrich_blocks_missing_pdfium_warns(monkeypatch: pytest.MonkeyPatch) -> None:
    import contractpack.anchors.pdf_geometry as geo

    monkeypatch.setattr(geo, "pdfium", None)
    from contractpack.models.types import Block

    blocks = [
        Block(id="b_1", page=1, type="paragraph", text="hello", order=0, char_span=[0, 5]),
    ]
    out, warnings = enrich_blocks_with_pdf_bbox(b"%PDF-1.4", blocks)
    assert out == blocks
    assert any("pypdfium2_missing" in w for w in warnings)
