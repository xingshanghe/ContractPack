"""Header field extraction + field query with source spans."""

from __future__ import annotations

from contractpack.config import load_config
from contractpack.fields import FIELD_ALIASES, build_field_index, query_fields
from contractpack.models.types import Block, Clause
from contractpack.rules.loader import load_rule_pack, rebuild_manifest
from contractpack.s4_extract import extract_slots


def test_header_and_party_slots_with_spans() -> None:
    rebuild_manifest()  # keep MANIFEST in sync for new rules in editable checkout
    # Clear cache so new rules load.
    load_rule_pack.cache_clear()
    rules = load_rule_pack()
    parse = load_config(no_model=True).parse

    blocks = [
        Block(id="b1", page=1, type="paragraph", text="GF—2026—2623", order=0, char_span=[0, 12]),
        Block(
            id="b2",
            page=1,
            type="heading",
            text="自愿性认证合同汇编",
            order=1,
            char_span=[13, 22],
        ),
        Block(
            id="b3",
            page=1,
            type="paragraph",
            text="合同类型：管理体系认证合同",
            order=2,
            char_span=[23, 40],
        ),
        Block(
            id="b4",
            page=1,
            type="paragraph",
            text="承办人：张三",
            order=3,
            char_span=[41, 48],
        ),
        Block(
            id="b5",
            page=1,
            type="paragraph",
            text="委托单位：华东认证有限公司",
            order=4,
            char_span=[49, 64],
        ),
    ]
    clauses = [
        Clause(
            key="第一条",
            uid="c1",
            text="第一条 总则。甲方：北京示例科技有限公司。签订日期2024年3月5日。",
            spans=[{"page": 2, "char": [100, 140]}],
        )
    ]

    out = extract_slots(clauses, rules=rules, parse=parse, blocks=blocks)
    by_name: dict[str, list] = {}
    for s in out.slots:
        by_name.setdefault(s.name, []).append(s)

    assert "contract.no" in by_name
    assert "contract.title" in by_name
    assert "contract.type" in by_name
    assert "handler" in by_name
    assert "org" in by_name
    assert "party" in by_name
    assert "date" in by_name

    # Party must use capture group value, not whole noisy phrase.
    party = by_name["party"][0]
    assert "北京示例科技有限公司" in party.value
    assert party.span and party.span.get("page") == 2
    assert party.span["char"][0] >= 100

    title = by_name["contract.title"][0]
    assert "自愿性认证合同汇编" in title.value
    assert title.span["page"] == 1
    assert title.clause.startswith("block:")

    # Noisy old party pattern must not fire.
    assert not any("适用" in s.value for s in by_name.get("party", []))


def test_query_fields_by_alias_and_location() -> None:
    rebuild_manifest()
    load_rule_pack.cache_clear()
    pkg = {
        "document": {"source": "demo.docx", "doc_id": "doc_x"},
        "slots": [
            {
                "id": "s1",
                "clause": "block:b2",
                "name": "contract.title",
                "value": "自愿性认证合同汇编",
                "normalized": {"text": "自愿性认证合同汇编"},
                "span": {"page": 1, "char": [13, 22]},
                "confidence": 0.95,
                "source": "rule",
            },
            {
                "id": "s2",
                "clause": "第一条",
                "name": "party",
                "value": "北京示例科技有限公司",
                "normalized": {"role": "甲方", "name": "北京示例科技有限公司"},
                "span": {"page": 2, "char": [110, 120]},
                "confidence": 1.0,
                "source": "rule",
            },
            {
                "id": "s3",
                "clause": "第一条",
                "name": "date",
                "value": "2024年3月5日",
                "normalized": {"date": "2024-03-05"},
                "span": {"page": 2, "char": [125, 135]},
                "confidence": 1.0,
                "source": "rule",
            },
        ],
        "clauses": [
            {
                "key": "第一条",
                "text": "第一条 总则。甲方：北京示例科技有限公司。",
                "spans": [{"page": 2, "char": [100, 140]}],
            }
        ],
        "blocks": [{"id": "b2", "page": 1, "text": "自愿性认证合同汇编", "char_span": [13, 22]}],
    }

    assert FIELD_ALIASES["合同名称"] == "contract.title"
    hits = query_fields(pkg, field="合同名称", q="认证")
    assert len(hits) == 1
    assert hits[0]["field"] == "contract.title"
    assert hits[0]["location"]["page"] == 1
    assert hits[0]["location"]["char"] == [13, 22]
    assert hits[0]["location"]["source"] == "demo.docx"

    idx = build_field_index(pkg)
    assert "party" in idx["fields"]
    assert idx["fields"]["party"][0]["value"] == "北京示例科技有限公司"

    party_hits = query_fields(pkg, field="当事人", q="示例")
    assert party_hits and party_hits[0]["location"]["clause"] == "第一条"
    assert party_hits[0]["location"]["anchor_text"]


def test_body_text_does_not_pollute_title_or_org() -> None:
    rebuild_manifest()
    load_rule_pack.cache_clear()
    rules = load_rule_pack()
    parse = load_config(no_model=True).parse

    clauses = [
        Clause(
            key="第三条",
            uid="c3",
            text="第三条 本合同未尽事宜适用服务合同。乙方应向北京示例科技有限公司支付费用。",
            spans=[{"page": 3, "char": [0, 40]}],
        )
    ]
    out = extract_slots(clauses, rules=rules, parse=parse, blocks=[])
    by_name: dict[str, list] = {}
    for s in out.slots:
        by_name.setdefault(s.name, []).append(s)

    assert "contract.title" not in by_name
    assert "org" not in by_name
    # party requires explicit 甲方/乙方： label with colon
    assert "party" not in by_name
