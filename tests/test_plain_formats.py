"""Plain-text family formats: txt / md / html / rtf."""

from __future__ import annotations

from pathlib import Path

from contractpack.engine import Engine


def test_txt_parses_to_blocks(tmp_path: Path) -> None:
    path = tmp_path / "contract.txt"
    path.write_text("第一条 总则\n\n本合同由甲乙双方签订。\n", encoding="utf-8")
    eng = Engine.from_config(no_model=True)
    plan = eng.route(path)
    assert plan.adapter_chain[0] == "plain_text"
    assert plan.tier == "A"
    doc = eng.parse(path)
    assert doc.format == "txt"
    assert doc.blocks
    assert any("总则" in b.text for b in doc.blocks)
    assert doc.pages[0].status == "ok"
    pkg = eng.package(doc)
    eng.verify(pkg)


def test_md_marks_headings(tmp_path: Path) -> None:
    path = tmp_path / "contract.md"
    path.write_text("# 保密协议\n\n## 第一条\n\n双方同意保密。\n", encoding="utf-8")
    eng = Engine.from_config(no_model=True)
    plan = eng.route(path)
    assert plan.adapter_chain[0] == "plain_text"
    doc = eng.parse(path)
    assert doc.format == "md"
    headings = [b for b in doc.blocks if b.type == "heading"]
    assert headings
    assert any(b.style.get("h") == 1 for b in headings)
    eng.verify(eng.package(doc))


def test_html_extracts_visible_text(tmp_path: Path) -> None:
    path = tmp_path / "contract.html"
    path.write_text(
        "<!DOCTYPE html><html><head><script>x=1</script><style>.a{}</style>"
        "<title>ignore</title></head><body>"
        "<h1>服务合同</h1><p>甲方应支付费用。</p>"
        "<table><tr><td>金额</td><td>100</td></tr></table>"
        "</body></html>",
        encoding="utf-8",
    )
    eng = Engine.from_config(no_model=True)
    plan = eng.route(path)
    assert plan.adapter_chain[0] == "html_dom"
    doc = eng.parse(path)
    assert doc.format == "html"
    text = " ".join(b.text for b in doc.blocks)
    assert "服务合同" in text
    assert "甲方应支付费用" in text
    assert "x=1" not in text
    eng.verify(eng.package(doc))


def test_rtf_strips_control_words(tmp_path: Path) -> None:
    path = tmp_path / "contract.rtf"
    path.write_text(
        r"{\rtf1\ansi\deff0 {\fonttbl {\f0 Times;}} \f0\fs24 第一条 定义\par 本合同术语。}",
        encoding="utf-8",
    )
    eng = Engine.from_config(no_model=True)
    plan = eng.route(path)
    assert plan.adapter_chain[0] == "rtf_text"
    doc = eng.parse(path)
    assert doc.format == "rtf"
    text = " ".join(b.text for b in doc.blocks)
    assert "第一条" in text
    assert "\\par" not in text
    eng.verify(eng.package(doc))
