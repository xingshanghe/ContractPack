"""Pluggable OCR provider: stub fallback + injectable fake engine."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from contractpack.engine import Engine
from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page
from contractpack.s2_parse.ocr.base import OcrProvider
from contractpack.s2_parse.ocr.registry import resolve_ocr_provider


class _FakeOcr:
    def version(self) -> str:
        return "fake-ocr@1"

    def available(self) -> bool:
        return True

    def ocr_image(self, blob: bytes, *, lang: str = "eng") -> tuple[list[Page], list[Block]]:
        page = Page(
            no=1,
            width=100.0,
            height=100.0,
            status="ok",
            adapter="fake_ocr",
            coverage=1.0,
            page_id=page_id(blob, 1, PARSER_VER, self.version()),
            reason_code="page_ok",
            ocr_conf=0.99,
        )
        block = Block(
            id="b_1",
            page=1,
            type="paragraph",
            text="扫描合同正文",
            order=0,
            char_span=[0, 6],
        )
        return [page], [block]

    def ocr_pdf_pages(
        self,
        blob: bytes,
        page_nos: list[int],
        *,
        lang: str = "eng",
        dpi: int = 200,
    ) -> tuple[list[Page], list[Block]]:
        pages: list[Page] = []
        blocks: list[Block] = []
        for i, no in enumerate(page_nos):
            pages.append(
                Page(
                    no=no,
                    width=595.0,
                    height=842.0,
                    status="ok",
                    adapter="fake_ocr",
                    coverage=1.0,
                    page_id=page_id(blob, no, PARSER_VER, self.version()),
                    reason_code="page_ok",
                    ocr_conf=0.95,
                )
            )
            text = f"页{no}扫描文本"
            blocks.append(
                Block(
                    id=f"b_{i + 1}",
                    page=no,
                    type="paragraph",
                    text=text,
                    order=i,
                    char_span=[0, len(text)],
                )
            )
        return pages, blocks


def test_resolve_none_returns_stub() -> None:
    provider = resolve_ocr_provider("none")
    assert provider.version() == "ocr_stub"
    assert not provider.available()


def test_scan_pdf_uses_injected_ocr(tmp_path: Path) -> None:
    pdf = tmp_path / "scanish.pdf"
    c = canvas.Canvas(str(pdf), pagesize=A4)
    c.showPage()
    c.showPage()
    c.save()

    eng = Engine.from_config(no_model=True, sets=["route.ocr_engine=none"])
    # Inject via parse settings path: monkeypatch registry by passing provider on engine.
    eng._ocr_provider = _FakeOcr()  # type: ignore[attr-defined]
    doc = eng.parse(pdf)
    assert all(p.status == "ok" for p in doc.pages)
    assert any("扫描" in b.text for b in doc.blocks)
    assert doc.versions.get("ocr") == "fake-ocr@1"
    pkg = eng.package(doc)
    eng.verify(pkg)
    assert pkg["document"]["quality"]["tier"] == "C"


def test_image_uses_injected_ocr(tmp_path: Path) -> None:
    png = tmp_path / "x.png"
    png.write_bytes(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753"
            "de0000000c4944415408d763f8ffff3f0005fe02fea57b032a0000000049454e44ae426082"
        )
    )
    eng = Engine.from_config(no_model=True, sets=["route.ocr_engine=none"])
    eng._ocr_provider = _FakeOcr()  # type: ignore[attr-defined]
    doc = eng.parse(png)
    assert len(doc.pages) == 1
    assert doc.pages[0].status == "ok"
    assert doc.blocks[0].text == "扫描合同正文"


def test_protocol_typing_accepts_fake() -> None:
    provider: OcrProvider = _FakeOcr()
    assert provider.available()
