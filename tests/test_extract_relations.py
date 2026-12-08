"""S4 slot extraction + S5 relation extraction tests."""

from __future__ import annotations

from pathlib import Path

from contractpack.config import load_config
from contractpack.engine import Engine
from contractpack.models.types import Clause
from contractpack.rules.loader import load_rule_pack
from contractpack.s4_extract import extract_slots
from contractpack.s5_relations import relate

FIXTURES = Path(__file__).parent / "fixtures"


def test_extract_ratio_and_amount_with_norm_ops() -> None:
    rules = load_rule_pack()
    parse = load_config(no_model=True).parse
    clause = Clause(
        key="第二条",
        uid="c_x",
        text="甲方应于验收合格后十个工作日内支付合同总价的30%，合计人民币100万元。",
        spans=[{"page": 1, "char": [0, 40]}],
    )
    out = extract_slots([clause], rules=rules, parse=parse)
    names = {s.name for s in out.slots}
    assert "payment.ratio" in names
    assert "amount" in names
    ratio = next(s for s in out.slots if s.name == "payment.ratio")
    assert ratio.normalized == {"ratio": 0.3}
    assert ratio.norm_ops
    assert all("op" in op and "lossless" in op for op in ratio.norm_ops)
    amount = next(s for s in out.slots if s.name == "amount")
    assert isinstance(amount.normalized, dict)
    assert amount.normalized.get("amount") == 1_000_000.0


def test_relations_resolve_and_unresolved() -> None:
    rules = load_rule_pack()
    clauses = [
        Clause(key="第一条", uid="c1", text="第一条 标的。", spans=[{"page": 1, "char": [0, 6]}]),
        Clause(
            key="第二条",
            uid="c2",
            text="第二条 付款按第一条执行，另见第99条。",
            spans=[{"page": 1, "char": [0, 20]}],
        ),
    ]
    out = relate(clauses, rules=rules)
    assert any(e.resolved_to == "第一条" for e in out.edges if e.type == "ref")
    assert out.unresolved_refs >= 1


def test_engine_package_fills_slots_and_relations() -> None:
    eng = Engine.from_config(no_model=True)
    doc = eng.parse(FIXTURES / "sample.docx")
    pkg = eng.package(doc)
    eng.verify(pkg)
    assert pkg["ledger"]["clauses_total"] >= 1
    # Fixture mentions 30% and 壹佰万元.
    slot_names = {s["name"] for s in pkg["slots"]}
    assert "payment.ratio" in slot_names or "amount" in slot_names
    assert isinstance(pkg["relations"], list)
