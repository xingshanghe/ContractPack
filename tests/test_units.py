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
