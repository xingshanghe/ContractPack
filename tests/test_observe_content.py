"""Content search / export helpers for observe UI."""

from __future__ import annotations

from contractpack.observe.content import (
    UNRESOLVED_NODE_ID,
    clause_label,
    enrich_relation,
    export_llm_context,
    list_content,
    relations_as_graph,
    search_package,
)


def _pkg() -> dict:
    return {
        "package_id": "pkg_x",
        "document": {"source": "t.docx", "quality": {"tier": "A"}},
        "clauses": [
            {
                "key": "1.1",
                "number": "1.1",
                "title": "付款",
                "text": "甲方应支付合同总价的30%",
                "type": "payment",
            },
            {
                "key": "2.1",
                "number": "2.1",
                "title": "交付期限",
                "text": "乙方应在签订后30日内交付",
                "type": "delivery",
            },
            {
                "key": "14.5",
                "number": "14.5",
                "title": "",
                "text": "甲方有权按上述第(3)项主张违约金",
                "type": "other",
            },
            {
                "key": "(3)",
                "number": "(3)",
                "title": "",
                "text": "逾期付款的，按日万分之五支付违约金",
                "type": "other",
            },
        ],
        "slots": [{"id": "s1", "clause": "1.1", "name": "payment.ratio", "value": "30%"}],
        "units": [
            {
                "id": "u_1",
                "header": "付款",
                "clauses": ["1.1"],
                "closure": [],
                "closure_status": "closed",
                "tokens": 10,
                "budget": 100,
                "dropped_refs": [],
                "self_contained": True,
            }
        ],
        "tables": [],
        "relations": [
            {"from": "1.1", "to": "2.1", "type": "ref", "text": "见第2.1条"},
            {
                "from": "14.5",
                "to": "(3)",
                "type": "ref",
                "text": "上述",
                "confidence": 0.9,
                "resolved_to": "(3)",
            },
        ],
    }


def test_search_finds_clause_and_slot() -> None:
    hits = search_package(_pkg(), "30%")
    kinds = {h["kind"] for h in hits}
    assert "clause" in kinds
    assert "slot" in kinds


def test_list_and_export() -> None:
    pkg = _pkg()
    listed = list_content(pkg, "clauses", limit=10)
    assert listed["ok"] and listed["total"] == 4
    exported = export_llm_context(pkg, keys=["1.1"])
    assert exported["ok"]
    assert "30%" in exported["markdown"]


def test_list_clauses_include_tree_fields_and_title_only() -> None:
    pkg = {
        "clauses": [
            {
                "key": "5",
                "uid": "c5",
                "number": "5",
                "title": "价款、报酬及支付方式",
                "text": "5 价款、报酬及支付方式",
                "type": "other",
                "parent": None,
                "children": ["5.1"],
                "level": 1,
                "path": ["5"],
                "confidence": 0.9,
                "spans": [],
            },
            {
                "key": "5.1",
                "uid": "c51",
                "number": "5.1",
                "title": "合同总价",
                "text": "5.1 合同总价为人民币壹佰万元。",
                "type": "other",
                "parent": "5",
                "children": [],
                "level": 2,
                "path": ["5", "5.1"],
                "confidence": 0.9,
                "spans": [],
            },
        ]
    }
    listed = list_content(pkg, "clauses", limit=10)
    assert listed["ok"] and listed["total"] == 2
    by_key = {c["key"]: c for c in listed["items"]}
    assert by_key["5"]["title_only"] is True
    assert by_key["5"]["children"] == ["5.1"]
    assert by_key["5"]["level"] == 1
    assert by_key["5"]["path"] == ["5"]
    assert by_key["5.1"]["title_only"] is False
    assert by_key["5.1"]["parent"] == "5"


def test_relations_as_graph_projects_nodes_and_edges() -> None:
    graph = relations_as_graph(
        [
            {"from": "1.1", "to": "2.1", "type": "ref", "text": "见第2.1条", "confidence": 0.9},
            {"from": "第四条", "to": None, "type": "ref", "text": "第四条", "confidence": 0.5},
            {"from": "3", "to": None, "type": "def", "text": "定义", "resolved_to": None},
        ]
    )
    assert graph["ok"]
    ids = {n["id"] for n in graph["nodes"]}
    assert ids == {"1.1", "2.1", "第四条", "3", UNRESOLVED_NODE_ID}
    assert graph["edge_count"] == 3
    resolved = next(e for e in graph["edges"] if e["source"] == "1.1")
    assert resolved["target"] == "2.1" and not resolved["unresolved"]
    dangling = next(e for e in graph["edges"] if e["source"] == "第四条")
    assert dangling["target"] == UNRESOLVED_NODE_ID and dangling["unresolved"]
    defined = next(e for e in graph["edges"] if e["type"] == "def")
    assert defined["source"] == defined["target"] == "3" and not defined["unresolved"]


def test_clause_label_prefers_title_then_snippet() -> None:
    assert clause_label({"key": "14.5", "number": "14.5", "title": "违约责任"}, "14.5") == "14.5 违约责任"
    assert clause_label(
        {"key": "(3)", "number": "(3)", "title": "", "text": "逾期付款的，按日万分之五支付违约金"},
        "(3)",
    ).startswith("(3) 逾期付款")
    assert clause_label(None, "missing") == "missing"


def test_enrich_relation_adds_endpoint_labels() -> None:
    pkg = _pkg()
    by_key = {c["key"]: c for c in pkg["clauses"]}
    original = pkg["relations"][1]
    enriched = enrich_relation(original, by_key)
    assert enriched is not original
    assert "from_label" not in original
    assert enriched["from"] == "14.5"
    assert enriched["to"] == "(3)"
    assert enriched["resolved_to"] == "(3)"
    assert enriched["from_label"].startswith("14.5 ")
    assert "上述" in enriched["from_label"]
    assert enriched["to_label"].startswith("(3) ")
    assert "违约金" in enriched["to_label"]
    assert enriched["resolved_label"] == enriched["to_label"]


def test_list_content_relations_include_labels() -> None:
    listed = list_content(_pkg(), "relations", limit=10)
    assert listed["ok"] and listed["total"] == 2
    by_from = {r["from"]: r for r in listed["items"]}
    assert by_from["1.1"]["from_label"] == "1.1 付款"
    assert by_from["1.1"]["to_label"] == "2.1 交付期限"
    assert by_from["14.5"]["to_label"].startswith("(3) ")
    assert by_from["14.5"]["resolved_label"] == by_from["14.5"]["to_label"]


def test_relations_as_graph_enriches_node_and_edge_labels() -> None:
    pkg = _pkg()
    graph = relations_as_graph(pkg["relations"], clauses=pkg["clauses"])
    nodes = {n["id"]: n for n in graph["nodes"]}
    assert nodes["1.1"]["title"] == "付款"
    assert nodes["1.1"]["label"] == "1.1 付款"
    assert nodes["(3)"]["label"].startswith("(3) ")
    edge = next(e for e in graph["edges"] if e["from"] == "14.5")
    assert edge["from_label"].startswith("14.5 ")
    assert edge["to_label"].startswith("(3) ")
    assert edge["resolved_label"] == edge["to_label"]
