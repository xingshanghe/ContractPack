"""OCR stub path: scan/image inputs produce explicit failed pages when OCR unavailable."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from contractpack.engine import Engine
from contractpack.s0_ingest import ingest
from contractpack.s1_route import build_route, probe_bytes


def test_scan_like_pdf_routes_ocr_and_stubs_pages(tmp_path: Path) -> None:
    # Nearly empty PDF → very low text_ratio → OCR plan.
    pdf = tmp_path / "scanish.pdf"
    c = canvas.Canvas(str(pdf), pagesize=A4)
    c.showPage()
    c.showPage()
    c.save()

    eng = Engine.from_config(no_model=True, sets=["route.ocr_engine=none"])
    plan = eng.route(pdf, explain=True)
    assert plan.tier == "C"
    assert "ocr_not_executed" in plan.expected_warnings
    assert any(v == "ocr" for v in plan.page_routes.values())

    doc = eng.parse(pdf)
    assert doc.pages
    assert all(p.status == "failed" for p in doc.pages)
    assert all(p.reason_code == "ocr_not_executed" for p in doc.pages)
    pkg = eng.package(doc)
    eng.verify(pkg)
    assert pkg["document"]["quality"]["tier"] == "C"
    assert pkg["ledger"]["failed_pages"]


def test_image_routes_to_ocr_stub(tmp_path: Path) -> None:
    png = tmp_path / "x.png"
    png.write_bytes(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753"
            "de0000000c4944415408d763f8ffff3f0005fe02fea57b032a0000000049454e44ae426082"
        )
    )
    ing = ingest(png)
    probe = probe_bytes(ing)
    plan = build_route(ing, probe)
    assert plan.adapter_chain[0] == "image_ocr_planned"
    eng = Engine.from_config(no_model=True, sets=["route.ocr_engine=none"])
    doc = eng.parse(png)
    assert len(doc.pages) == 1
    assert doc.pages[0].reason_code == "ocr_not_executed"
