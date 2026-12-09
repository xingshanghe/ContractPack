"""S6 units + closure integrity tests."""

from __future__ import annotations

from pathlib import Path

from contractpack.engine import Engine
from contractpack.models.types import Clause, Edge
from contractpack.s6_units import assert_no_silent_drop, build_units

FIXTURES = Path(__file__).parent / "fixtures"


def test_closed_unit_when_no_refs() -> None:
    clauses = [
        Clause(key="1", uid="c1", text="正文" * 20, spans=[{"page": 1, "char": [0, 40]}]),
    ]
    out = build_units(clauses, edges=[], budget=2400)
    assert len(out.units) == 1
    u = out.units[0]
    assert u.closure_status == "closed"
    assert u.self_contained is True
    assert u.dropped_refs == []
    assert not assert_no_silent_drop(out.units)


def test_long_ref_chain_lists_dropped_refs() -> None:
    clauses = [
        Clause(key="1", uid="c1", text="主条款" + ("字" * 100), spans=[{"page": 1, "char": [0, 10]}]),
        Clause(key="2", uid="c2", text="引用目标A" + ("甲" * 2000), spans=[{"page": 1, "char": [0, 10]}]),
        Clause(key="3", uid="c3", text="引用目标B" + ("乙" * 2000), spans=[{"page": 1, "char": [0, 10]}]),
    ]
    edges = [
        Edge(from_="1", to="2", type="ref", text="第2条", confidence=0.9, resolved_to="2"),
        Edge(from_="1", to="3", type="ref", text="第3条", confidence=0.9, resolved_to="3"),
    ]
    out = build_units(clauses, edges, budget=200)  # tiny budget forces drops
    u = next(x for x in out.units if x.clauses == ["1"])
    assert u.dropped_refs
    assert u.closure_status in {"partial", "open"}
    assert u.self_contained is False
    assert "1" not in u.dropped_refs
    assert not any(i.endswith("closed_with_drops") for i in assert_no_silent_drop(out.units))


def test_engine_builds_units_by_default() -> None:
    eng = Engine.from_config(no_model=True)
    doc = eng.parse(FIXTURES / "sample.docx")
    pkg = eng.package(doc, units=True)
    eng.verify(pkg)
    assert len(pkg["units"]) >= 1
    for u in pkg["units"]:
        assert u["tokens"] <= u["budget"]
        if u["closure_status"] == "closed":
            assert u["self_contained"] is True
            assert u["dropped_refs"] == []


def test_build_units_skips_title_only_parents() -> None:
    clauses = [
        Clause(
            key="5",
            uid="c5",
            text="5. 价款、报酬及支付方式",
            spans=[{"page": 1, "char": [0, 10]}],
            number="5",
            title="价款、报酬及支付方式",
            path=["5"],
            level=1,
            children=["5.1"],
        ),
        Clause(
            key="5.1",
            uid="c51",
            text="5.1 合同总价为人民币壹佰万元。",
            spans=[{"page": 1, "char": [0, 20]}],
            number="5.1",
            title="合同总价",
            path=["5", "5.1"],
            parent="5",
            level=2,
            children=[],
        ),
    ]
    out = build_units(clauses, edges=[], budget=2400)
    keys = [u.clauses[0] for u in out.units]
    assert "5" not in keys
    assert "5.1" in keys
    child = next(u for u in out.units if u.clauses == ["5.1"])
    assert "5" in child.header


def test_salvaged_clause_units_are_degraded() -> None:
    clauses = [
        Clause(
            key="auto.1",
            uid="c1",
            text="无标题散文条款正文" * 5,
            spans=[{"page": 1, "char": [0, 40]}],
            source="orphan_salvage",
            confidence=0.45,
        ),
    ]
    out = build_units(clauses, edges=[], budget=2400)
    assert len(out.units) == 1
    assert out.units[0].degrade >= 1


def test_build_units_keeps_parent_when_body_present() -> None:
    clauses = [
        Clause(
            key="5",
            uid="c5",
            text="5 价款\n双方约定支付分三期。",
            spans=[{"page": 1, "char": [0, 20]}],
            number="5",
            title="价款",
            path=["5"],
            level=1,
            children=["5.1"],
        ),
        Clause(
            key="5.1",
            uid="c51",
            text="5.1 首期支付30%。",
            spans=[{"page": 1, "char": [0, 10]}],
            number="5.1",
            title="首期",
            path=["5", "5.1"],
            parent="5",
            level=2,
        ),
    ]
    out = build_units(clauses, edges=[], budget=2400)
    keys = {u.clauses[0] for u in out.units}
    assert keys == {"5", "5.1"}
