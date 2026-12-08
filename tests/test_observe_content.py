"""Content search / export helpers for observe UI."""

from __future__ import annotations

from contractpack.observe.content import export_llm_context, list_content, search_package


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
            }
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
        "relations": [{"from": "1.1", "to": "2.1", "type": "ref", "text": "见第2.1条"}],
    }


def test_search_finds_clause_and_slot() -> None:
    hits = search_package(_pkg(), "30%")
    kinds = {h["kind"] for h in hits}
    assert "clause" in kinds
    assert "slot" in kinds


def test_list_and_export() -> None:
    pkg = _pkg()
    listed = list_content(pkg, "clauses", limit=10)
    assert listed["ok"] and listed["total"] == 1
    exported = export_llm_context(pkg, keys=["1.1"])
    assert exported["ok"]
    assert "30%" in exported["markdown"]
