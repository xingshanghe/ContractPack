"""OFD zip+XML native parse."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from contractpack.engine import Engine


def _minimal_ofd_bytes(*, text: str = "第一条 保密义务") -> bytes:
    ofd_xml = """<?xml version="1.0" encoding="UTF-8"?>
<ofd:OFD xmlns:ofd="http://www.ofdspec.org/2016" Version="1.0" DocType="OFD">
  <ofd:DocBody>
    <ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot>
  </ofd:DocBody>
</ofd:OFD>
"""
    doc_xml = """<?xml version="1.0" encoding="UTF-8"?>
<ofd:Document xmlns:ofd="http://www.ofdspec.org/2016">
  <ofd:Pages>
    <ofd:Page ID="1" BaseLoc="Pages/Page_0"/>
  </ofd:Pages>
</ofd:Document>
"""
    content_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<ofd:Content xmlns:ofd="http://www.ofdspec.org/2016">
  <ofd:Layer>
    <ofd:TextObject ID="1" Boundary="10 10 200 20">
      <ofd:TextCode X="10" Y="25">{text}</ofd:TextCode>
    </ofd:TextObject>
    <ofd:TextObject ID="2" Boundary="10 40 200 20">
      <ofd:TextCode X="10" Y="55">双方应严格保密。</ofd:TextCode>
    </ofd:TextObject>
  </ofd:Layer>
</ofd:Content>
"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("OFD.xml", ofd_xml)
        zf.writestr("Doc_0/Document.xml", doc_xml)
        zf.writestr("Doc_0/Pages/Page_0/Content.xml", content_xml)
    return buf.getvalue()


def test_ofd_routes_and_parses(tmp_path: Path) -> None:
    path = tmp_path / "contract.ofd"
    path.write_bytes(_minimal_ofd_bytes())
    eng = Engine.from_config(no_model=True)
    plan = eng.route(path, explain=True)
    assert plan.adapter_chain[0] == "ofd_xml"
    assert plan.tier in {"A", "B"}
    doc = eng.parse(path)
    assert doc.format == "ofd"
    text = " ".join(b.text for b in doc.blocks)
    assert "保密义务" in text
    assert "双方应严格保密" in text
    assert doc.pages[0].status == "ok"
    pkg = eng.package(doc)
    eng.verify(pkg)


def test_ofd_page_order_is_numeric_not_lexical(tmp_path: Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "OFD.xml",
            '<?xml version="1.0"?><ofd:OFD xmlns:ofd="http://www.ofdspec.org/2016">'
            "<ofd:DocBody><ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot>"
            "</ofd:DocBody></ofd:OFD>",
        )
        zf.writestr(
            "Doc_0/Document.xml",
            '<?xml version="1.0"?><ofd:Document xmlns:ofd="http://www.ofdspec.org/2016">'
            "<ofd:Pages>"
            '<ofd:Page ID="1" BaseLoc="Pages/Page_0"/>'
            '<ofd:Page ID="2" BaseLoc="Pages/Page_1"/>'
            '<ofd:Page ID="3" BaseLoc="Pages/Page_10"/>'
            "</ofd:Pages></ofd:Document>",
        )
        for name, text in (
            ("Doc_0/Pages/Page_0/Content.xml", "PAGE_ZERO"),
            ("Doc_0/Pages/Page_1/Content.xml", "PAGE_ONE"),
            ("Doc_0/Pages/Page_10/Content.xml", "PAGE_TEN"),
        ):
            zf.writestr(
                name,
                '<?xml version="1.0"?><ofd:Content xmlns:ofd="http://www.ofdspec.org/2016">'
                f"<ofd:TextObject><ofd:TextCode>{text}</ofd:TextCode></ofd:TextObject>"
                "</ofd:Content>",
            )
    path = tmp_path / "multi.ofd"
    path.write_bytes(buf.getvalue())
    doc = Engine.from_config(no_model=True).parse(path)
    assert [b.text for b in doc.blocks] == ["PAGE_ZERO", "PAGE_ONE", "PAGE_TEN"]
    assert [b.page for b in doc.blocks] == [1, 2, 3]


def test_ofd_empty_content_marks_failed(tmp_path: Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "OFD.xml",
            '<?xml version="1.0"?><ofd:OFD xmlns:ofd="http://www.ofdspec.org/2016">'
            "<ofd:DocBody><ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot>"
            "</ofd:DocBody></ofd:OFD>",
        )
        zf.writestr(
            "Doc_0/Document.xml",
            '<?xml version="1.0"?><ofd:Document xmlns:ofd="http://www.ofdspec.org/2016">'
            "<ofd:Pages><ofd:Page ID=\"1\" BaseLoc=\"Pages/Page_0\"/></ofd:Pages>"
            "</ofd:Document>",
        )
        zf.writestr(
            "Doc_0/Pages/Page_0/Content.xml",
            '<?xml version="1.0"?><ofd:Content xmlns:ofd="http://www.ofdspec.org/2016"/>',
        )
    path = tmp_path / "empty.ofd"
    path.write_bytes(buf.getvalue())
    eng = Engine.from_config(no_model=True)
    doc = eng.parse(path)
    assert doc.pages[0].status == "failed"
    assert doc.blocks == []
