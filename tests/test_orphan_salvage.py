"""Phase-1 orphan salvage: prose / soft-heading non-standard contracts."""

from __future__ import annotations

from pathlib import Path

from contractpack.config import load_config
from contractpack.engine import Engine
from contractpack.models.types import Block
from contractpack.rules.loader import load_rule_pack
from contractpack.s3_structure import structure_blocks

FIXTURES = Path(__file__).parent / "fixtures"


def test_prose_nonstd_yields_salvaged_clauses_and_units() -> None:
    eng = Engine.from_config(no_model=True)
    doc = eng.parse(FIXTURES / "prose_nonstd.txt")
    assert len(doc.clauses) >= 1
    assert any(c.source == "orphan_salvage" for c in doc.clauses)
    assert any(w.startswith("orphan_salvaged:") for w in doc.warnings)

    pkg = eng.package(doc, units=True)
    eng.verify(pkg)
    assert len(pkg["units"]) >= 1
    salvaged_keys = {c.key for c in doc.clauses if c.source == "orphan_salvage"}
    unit_clause_keys = {u["clauses"][0] for u in pkg["units"]}
    assert salvaged_keys & unit_clause_keys
    for u in pkg["units"]:
        if u["clauses"][0] in salvaged_keys:
            assert u["degrade"] >= 1


def test_soft_headings_create_multiple_auto_clauses() -> None:
    eng = Engine.from_config(no_model=True)
    doc = eng.parse(FIXTURES / "soft_headings_nonstd.txt")
    salvaged = [c for c in doc.clauses if c.source == "orphan_salvage"]
    assert len(salvaged) >= 2
    titles = " ".join((c.title or "") + " " + c.text for c in salvaged)
    assert "合作事项" in titles or "付款" in titles


def test_orphan_salvage_can_be_disabled() -> None:
    cfg = load_config(sets=["parse.orphan_salvage=false"], no_model=True)
    rules = load_rule_pack()
    blocks = [
        Block(id="b1", page=1, type="paragraph", text="没有标题的第一段正文内容足够长。", order=0),
        Block(id="b2", page=1, type="paragraph", text="继续第二段说明双方权利义务关系。", order=1),
    ]
    result = structure_blocks(blocks, rules=rules, parse=cfg.parse, executor=None)
    assert result.clauses == []
    assert len(result.orphan_blocks) >= 2
    assert not any(w.startswith("orphan_salvaged:") for w in result.warnings)


def test_standard_docx_not_swallowed_by_salvage() -> None:
    eng = Engine.from_config(no_model=True)
    doc = eng.parse(FIXTURES / "sample.docx")
    assert len(doc.clauses) >= 3
    # Body under real headings must remain rule/style sourced, not salvage.
    assert not all(c.source == "orphan_salvage" for c in doc.clauses)
    ruleish = [c for c in doc.clauses if c.source != "orphan_salvage"]
    assert len(ruleish) >= 2


def test_salvage_avoids_key_collision_with_existing_clause() -> None:
    from contractpack.s3_orphan_salvage import salvage_orphans
    from contractpack.models.types import Clause

    cfg = load_config(no_model=True)
    rules = load_rule_pack()
    existing = [
        Clause(
            key="第一条",
            uid="c0",
            text="第一条 已有条款",
            spans=[{"page": 1, "char": [0, 10]}],
            number="第一条",
            source="rule",
            confidence=0.9,
        )
    ]
    orphans = [
        Block(
            id="b1",
            page=1,
            type="paragraph",
            text="第一条 重复编号的长正文需要落成合成条款。",
            order=0,
        )
    ]
    out = salvage_orphans(
        orphans,
        existing_clauses=existing,
        numbering=rules.numbering,
        parse=cfg.parse,
    )
    assert len(out.clauses) == 1
    assert out.clauses[0].key.startswith("auto.")
    assert any("salvage_key_collision" in w for w in out.warnings)


def test_short_unsalvaged_orphan_is_retained() -> None:
    cfg = load_config(sets=["parse.orphan_salvage_min_chars=40"], no_model=True)
    rules = load_rule_pack()
    blocks = [
        Block(id="b1", page=1, type="paragraph", text="短附言。", order=0),
    ]
    result = structure_blocks(blocks, rules=rules, parse=cfg.parse, executor=None)
    assert result.clauses == []
    assert any(b.id == "b1" for b in result.orphan_blocks)
    assert result.stats.get("orphans", 0) >= 1
