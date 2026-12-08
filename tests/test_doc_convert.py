"""Legacy .doc: LibreOffice when present, silent OLE fallback otherwise."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from contractpack.engine import Engine
from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page
from contractpack.s2_parse.convert import find_libreoffice, try_convert_doc_to_docx
from contractpack.s2_parse.doc_legacy import extract_doc_ole_text, parse_legacy_doc


def test_doc_falls_back_without_libreoffice(tmp_path: Path) -> None:
    path = tmp_path / "legacy.doc"
    # OLE magic + embedded UTF-16LE contract text for heuristic extract.
    payload = "第一条 总则\n本合同由甲乙双方签订。".encode("utf-16-le")
    path.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64 + payload)

    eng = Engine.from_config(no_model=True)
    with patch("contractpack.s2_parse.convert.find_libreoffice", return_value=None):
        doc = eng.parse(path)

    assert doc.format == "doc"
    assert doc.blocks
    assert any("总则" in b.text for b in doc.blocks)
    assert "doc_ole_fallback" in doc.warnings
    # Must not surface LibreOffice to the caller as an exception/message.
    assert all("libreoffice" not in w.lower() for w in doc.warnings)
    pkg = eng.package(doc)
    eng.verify(pkg)


def test_find_libreoffice_none_when_absent() -> None:
    with patch("shutil.which", return_value=None):
        assert find_libreoffice() is None


def test_try_convert_returns_none_without_soffice() -> None:
    blob = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32
    with patch("contractpack.s2_parse.convert.find_libreoffice", return_value=None):
        assert try_convert_doc_to_docx(blob) is None


def test_parse_legacy_prefers_docx_convert_when_available() -> None:
    from contractpack.s2_parse.docx import parse_docx

    fake_docx_pages = [
        Page(
            no=1,
            width=595.0,
            height=842.0,
            status="ok",
            adapter="docx_ooxml",
            coverage=1.0,
            page_id=page_id(b"x", 1, PARSER_VER, "none"),
            reason_code="page_ok",
        )
    ]
    fake_docx_blocks = [
        Block(id="b_1", page=1, type="paragraph", text="converted", order=0, char_span=[0, 9])
    ]

    with (
        patch(
            "contractpack.s2_parse.doc_legacy.try_convert_doc_to_docx",
            return_value=b"PK fake",
        ),
        patch(
            "contractpack.s2_parse.doc_legacy.parse_docx",
            return_value=(fake_docx_pages, fake_docx_blocks),
        ),
    ):
        pages, blocks, warnings = parse_legacy_doc(b"\xd0\xcf\x11\xe0" + b"\x00" * 20)

    assert blocks[0].text == "converted"
    assert warnings == []
    assert pages[0].adapter == "docx_ooxml"
    _ = parse_docx  # imported for clarity in patch target module path


def test_extract_doc_ole_text_finds_utf16() -> None:
    text = "保密协议条款"
    blob = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32 + text.encode("utf-16-le")
    assert "保密协议" in extract_doc_ole_text(blob)
