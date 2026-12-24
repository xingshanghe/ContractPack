"""Upstream locate API: hard + soft anchors in one renderer-ready payload."""

from __future__ import annotations

import json
import threading
from dataclasses import replace
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

from contractpack.anchors.locate import LOCATION_SCHEMA, locate
from contractpack.cli import main
from contractpack.engine import Engine
from contractpack.observe import facade as obs_facade
from contractpack.observe.client import ObserveClient, ObserveClientError
from contractpack.observe.web import ObserveHandler, ObserveSession
from contractpack.tools.handlers import invoke
from contractpack.tools.schemas import TOOL_NAMES
from contractpack.tools.session import ToolSession

FIXTURES = Path(__file__).parent / "fixtures"


def _pdfish_pkg() -> dict:
    return {
        "package_id": "pkg_loc",
        "package_hash": "c" * 64,
        "document": {
            "doc_id": "doc_loc",
            "source": "合同.pdf",
            "format": "pdf",
            "pages": 1,
            "page_map": [
                {
                    "page": 1,
                    "width": 595.0,
                    "height": 842.0,
                    "status": "ok",
                }
            ],
            "quality": {"tier": "A"},
        },
        "blocks": [
            {
                "id": "b_1",
                "page": 1,
                "type": "paragraph",
                "text": "甲方应在验收后三十日内支付合同价款。",
                "order": 0,
                "char_span": [0, 18],
                "bbox": [72.0, 300.0, 520.0, 360.0],
            }
        ],
        "clauses": [
            {
                "key": "3.2",
                "uid": "u3.2",
                "text": "甲方应在验收后三十日内支付合同价款。",
                "spans": [
                    {
                        "page": 1,
                        "char": [0, 18],
                        "bbox": [72.0, 300.0, 520.0, 360.0],
                        "coord_space": "pdf_user_space",
                        "quote": {
                            "exact": "甲方应在验收后三十日内支付合同价款。",
                            "prefix": "",
                            "suffix": "",
                        },
                    }
                ],
            }
        ],
        "slots": [
            {
                "id": "s_pay",
                "clause": "3.2",
                "name": "payment.term",
                "value": "验收后三十日内",
                "span": {
                    "page": 1,
                    "char": [4, 11],
                    "bbox": [72.0, 300.0, 520.0, 360.0],
                    "coord_space": "pdf_user_space",
                    "quote": {"exact": "验收后三十日内"},
                },
            }
        ],
    }


def _docx_pkg() -> dict:
    eng = Engine.from_config(no_model=True)
    eng.settings = replace(
        eng.settings,
        route=replace(eng.settings.route, pdf_geometry="off"),
    )
    parsed = eng.parse(FIXTURES / "sample.docx")
    return eng.package(parsed, units=False)


def _write_pkg(tmp: Path, pkg: dict) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "contract-package.json").write_text(
        json.dumps(pkg, ensure_ascii=False),
        encoding="utf-8",
    )
    return tmp


def test_locate_quote_collapses_clause_and_block_to_one_hit() -> None:
    result = locate(_pdfish_pkg(), exact="验收后三十日内", prefix="甲方应在", suffix="支付")
    assert result["ok"] is True
    assert result["schema"] == LOCATION_SCHEMA
    assert result["status"] == "exact"
    assert result["count"] == 1
    hit = result["hits"][0]
    assert hit["hard"]["clause_key"] == "3.2"
    assert hit["hard"]["block_id"] == "b_1"
    assert hit["hard"]["page"] == 1
    assert hit["hard"]["char"] == [4, 11]
    assert hit["hard"]["bbox"] == [72.0, 300.0, 520.0, 360.0]
    assert hit["hard"]["coord_space"] == "pdf_user_space"
    assert hit["soft"]["quote"]["exact"] == "验收后三十日内"
    assert "甲方应在" in (hit["soft"]["quote"].get("prefix") or "")
    assert hit["precision"]["text"] == "snippet"
    assert hit["precision"]["geometry"] == "block"
    assert hit["citation"]["label"] == "3.2 · p1"
    assert hit["citation"]["ref"] == hit["hit_id"]
    assert hit["citation"]["quote"] == "验收后三十日内"
    labels = hit["citation"]["labels"]
    assert labels["clause_page"] == "3.2 · p1"
    assert labels["file_page"] == "合同.pdf:p1"
    assert labels["page_char"] == "p1:4-11"
    assert labels["file_char"] == "合同.pdf:4-11"
    assert labels["block"] == "b_1"
    assert labels["package_line"] == "合同.pdf:L1"
    assert labels["hit"] == hit["hit_id"]
    assert hit["hard"]["line"]["start"] == 1
    assert hit["hard"]["line"]["end"] == 1
    assert hit["hard"]["line"]["page_start"] == 1
    assert hit["hard"]["line"]["page_end"] == 1
    assert hit["hard"]["char"] == [4, 11]
    assert hit["citation"]["span"]["start"]["char"] == 4
    assert hit["citation"]["span"]["end"]["char"] == 11
    assert hit["citation"]["span"]["start"]["line"] == 1
    assert hit["citation"]["span"]["end"]["line"] == 1
    assert hit["hard"]["line"]["source"] is None
    assert hit["hard"]["line"]["kind"] == "extracted_block"
    dumped = json.dumps(result)
    assert "screen_x" not in dumped
    assert "viewport_px" not in dumped
    assert result["document"]["source"] == "合同.pdf"
    assert result["render"]["forbid_screen_pixels"] is True


def test_locate_derives_page_relative_bbox_norm() -> None:
    result = locate(_pdfish_pkg(), exact="验收后三十日内")
    hit = result["hits"][0]
    norm = hit["hard"]["bbox_norm"]
    assert len(norm) == 4
    assert abs(norm[0] - 72.0 / 595.0) < 1e-6
    assert abs(norm[2] - 520.0 / 595.0) < 1e-6
    # PDF origin is bottom-left; normalized box is top-left, y down.
    assert abs(norm[1] - (842.0 - 360.0) / 842.0) < 1e-6
    assert abs(norm[3] - (842.0 - 300.0) / 842.0) < 1e-6
    assert hit["hard"]["page_size"]["unit"] == "pt"
    assert hit["hard"]["page_size"]["origin"] == "bottom_left"


def test_locate_clause_key_without_quote() -> None:
    result = locate(_pdfish_pkg(), clause_key="3.2")
    assert result["status"] == "exact"
    hit = result["hits"][0]
    assert hit["hard"]["clause_key"] == "3.2"
    assert hit["soft"]["quote"]["exact"].startswith("甲方应在")
    assert hit["text"].startswith("甲方应在")


def test_locate_slot_id() -> None:
    result = locate(_pdfish_pkg(), slot_id="s_pay")
    assert result["status"] == "exact"
    hit = result["hits"][0]
    assert hit["hard"]["slot_id"] == "s_pay"
    assert hit["hard"]["clause_key"] == "3.2"
    assert hit["text"] == "验收后三十日内" or "验收后三十日内" in hit["text"]


def test_locate_ambiguous_does_not_pick() -> None:
    pkg = {
        "package_id": "pkg_amb",
        "document": {"source": "a.docx", "format": "docx", "pages": 1, "page_map": []},
        "blocks": [],
        "clauses": [
            {"key": "1", "text": "付款 条款甲 付款", "spans": [{"page": 1, "char": [0, 10]}]},
        ],
        "slots": [],
    }
    result = locate(pkg, exact="付款")
    assert result["status"] == "ambiguous"
    assert result["count"] >= 2
    assert all(h["hard"]["clause_key"] == "1" for h in result["hits"])


def test_locate_unresolved_and_missing_selector() -> None:
    miss = locate(_pdfish_pkg(), exact="___no_such_quote_zzz___")
    assert miss["ok"] is True
    assert miss["status"] == "unresolved"
    assert miss["hits"] == []

    bad = locate(_pdfish_pkg())
    assert bad["ok"] is False
    assert "selector" in bad["error"]


def test_locate_docx_has_no_fake_bbox() -> None:
    pkg = _docx_pkg()
    clauses = pkg.get("clauses") or []
    assert clauses
    snippet = str(clauses[0].get("text") or "")[:8]
    result = locate(pkg, exact=snippet)
    assert result["ok"] is True
    assert result["status"] in {"exact", "ambiguous"}
    assert result["hits"]
    for hit in result["hits"]:
        assert hit["hard"].get("bbox") is None
        assert hit["precision"]["geometry"] in {"page", "none"}
        assert hit["soft"]["quote"]["exact"]
        assert hit["render"]["highlight"]["prefer"] == "quote_search"


def test_locate_anchor_tool_returns_canonical_payload(tmp_path: Path) -> None:
    _write_pkg(tmp_path / "run", _pdfish_pkg())
    session = ToolSession(out_root=tmp_path, active_run="run", no_model=True)
    payload, _ = invoke(
        "locate_anchor",
        {"exact": "验收后三十日内", "prefix": "甲方应在"},
        session,
    )
    assert payload["ok"] is True
    assert payload["schema"] == LOCATION_SCHEMA
    assert payload["status"] == "exact"
    assert payload["hits"][0]["hard"]["clause_key"] == "3.2"
    # Backward-compatible thin fields remain on each hit.
    assert payload["hits"][0]["page"] == 1
    assert payload["hits"][0]["exact"] == "验收后三十日内"

    by_clause, _ = invoke("locate_anchor", {"clause_key": "3.2"}, session)
    assert by_clause["ok"] is True
    assert by_clause["status"] == "exact"


def test_locate_anchor_schema_allows_clause_or_slot() -> None:
    assert "locate_anchor" in TOOL_NAMES
    from contractpack.tools.schemas import tool_definitions

    loc = next(d for d in tool_definitions() if d["name"] == "locate_anchor")
    required = loc["parameters"].get("required") or []
    assert "exact" not in required
    props = loc["parameters"]["properties"]
    assert "clause_key" in props
    assert "slot_id" in props
    assert "block_id" in props


def test_locate_block_id_char_and_page_filter() -> None:
    pkg = _pdfish_pkg()
    by_block = locate(pkg, block_id="b_1")
    assert by_block["status"] == "exact"
    hit = by_block["hits"][0]
    assert hit["hard"]["block_id"] == "b_1"
    assert hit["citation"]["label"].startswith("b_1") or "p1" in hit["citation"]["label"]

    by_char = locate(pkg, char=[4, 11])
    assert by_char["ok"] is True
    assert by_char["status"] == "exact"
    assert by_char["hits"][0]["hard"]["char"] == [4, 11]
    assert "验收" in by_char["hits"][0]["text"]

    filtered = locate(pkg, exact="验收后三十日内", page=9)
    assert filtered["status"] == "unresolved"

    by_uid = locate(pkg, clause_key="u3.2")
    assert by_uid["status"] == "exact"
    assert by_uid["hits"][0]["hard"]["clause_key"] == "3.2"


def test_locate_missing_ids_and_invalid_char() -> None:
    pkg = _pdfish_pkg()
    assert locate(pkg, block_id="missing")["status"] == "unresolved"
    assert locate(pkg, slot_id="missing")["status"] == "unresolved"
    assert locate(pkg, char=[99, 100])["status"] == "unresolved"
    bad_char = locate(pkg, char=[4])  # type: ignore[arg-type]
    assert bad_char["ok"] is False


def test_locate_slot_block_clause_and_top_left_norm() -> None:
    pkg = {
        "package_id": "pkg_html",
        "document": {
            "source": "a.html",
            "format": "html",
            "pages": 1,
            "page_map": [{"no": 1, "width": 100.0, "height": 200.0, "status": "ok"}, "skip"],
        },
        "blocks": [
            {
                "id": "b_only",
                "page": 1,
                "text": "仅块文本验收后三十日内结束",
                "char_span": [0, 14],
                "bbox": [10.0, 20.0, 50.0, 40.0],
            }
        ],
        "clauses": [],
        "slots": [
            {
                "id": "s_block",
                "clause": "block:b_only",
                "value": "验收后三十日内",
                "span": {"page": 1, "char": [4, 11], "bbox": [10.0, 20.0, 50.0, 40.0]},
            }
        ],
    }
    by_slot = locate(pkg, slot_id="s_block")
    assert by_slot["status"] == "exact"
    assert by_slot["hits"][0]["hard"]["slot_id"] == "s_block"
    assert by_slot["hits"][0]["citation"]["kind"] in {"clause_page", "page_char"}

    by_block = locate(pkg, block_id="b_only")
    hit = by_block["hits"][0]
    assert hit["citation"]["kind"] == "page_char"
    assert "p1" in hit["citation"]["label"]
    norm = hit["hard"]["bbox_norm"]
    assert abs(norm[0] - 0.1) < 1e-6
    assert abs(norm[1] - 0.1) < 1e-6
    assert hit["hard"]["page_size"]["origin"] == "top_left"

    quote_hit = locate(pkg, exact="验收后三十日内")
    assert quote_hit["status"] == "exact"
    assert quote_hit["hits"][0]["hard"].get("block_id") == "b_only"


def test_facade_locate_without_package(tmp_path: Path) -> None:
    missing = obs_facade.locate(tmp_path / "empty", exact="付款")
    assert missing["ok"] is False
    assert missing["hits"] == []


def test_http_locate_rejects_bad_page_and_char(tmp_path: Path) -> None:
    _write_pkg(tmp_path / "run", _pdfish_pkg())
    session = ObserveSession(out_dir=tmp_path)
    session.active_rel = "run"
    handler = partial(ObserveHandler, session=session)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = ObserveClient(f"http://127.0.0.1:{port}")
        try:
            client.locate(exact="付款", page="x")
            raise AssertionError("bad page should fail")
        except ObserveClientError as exc:
            assert "page" in str(exc)
        try:
            client.get("/api/locate", exact="付款", char="1")
            raise AssertionError("bad char should fail")
        except ObserveClientError as exc:
            assert "char" in str(exc)
        via_char = client.locate(char=[4, 11])
        assert via_char["ok"] is True
        assert via_char["status"] == "exact"
    finally:
        server.shutdown()
        server.server_close()


def test_cli_locate_rejects_bad_char(tmp_path: Path, capsys) -> None:
    out = _write_pkg(tmp_path / "run", _pdfish_pkg())
    assert main(["observe", "locate", str(out), "--char", "nope"]) != 0
    captured = capsys.readouterr()
    err = json.loads(captured.err or captured.out)
    assert err["ok"] is False
    assert main(["observe", "locate", str(out), "--char", "4,11"]) == 0
    ok = json.loads(capsys.readouterr().out)
    assert ok["status"] == "exact"


def test_facade_http_cli_locate_parity(tmp_path: Path, capsys) -> None:
    out = _write_pkg(tmp_path / "run", _pdfish_pkg())
    via_facade = obs_facade.locate(out, exact="验收后三十日内", prefix="甲方应在")
    assert via_facade["ok"] is True
    assert via_facade["status"] == "exact"

    assert main(["observe", "locate", str(out), "--exact", "验收后三十日内", "--prefix", "甲方应在"]) == 0
    via_cli = json.loads(capsys.readouterr().out)
    assert via_cli["status"] == "exact"
    assert via_cli["hits"][0]["hard"]["page"] == 1

    session = ObserveSession(out_dir=tmp_path)
    session.active_rel = "run"
    handler = partial(ObserveHandler, session=session)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = ObserveClient(f"http://127.0.0.1:{port}")
        via_http = client.locate(exact="验收后三十日内", prefix="甲方应在")
        assert via_http["status"] == "exact"
        assert via_http["hits"][0]["soft"]["quote"]["exact"] == "验收后三十日内"
        via_post = client.post_json(
            "/api/locate",
            {"clause_key": "3.2"},
        )
        assert via_post["status"] == "exact"
        assert via_post["hits"][0]["hard"]["clause_key"] == "3.2"
    finally:
        server.shutdown()
        server.server_close()


def _pdf_pkg() -> dict:
    eng = Engine.from_config(no_model=True)
    eng.settings = replace(
        eng.settings,
        route=replace(eng.settings.route, pdf_geometry="off"),
    )
    parsed = eng.parse(FIXTURES / "sample_text.pdf")
    return eng.package(parsed, units=False)


def test_locate_real_docx_clause_key_is_one_hit() -> None:
    pkg = _docx_pkg()
    result = locate(pkg, clause_key="第一条")
    assert result["status"] == "exact"
    assert result["count"] == 1
    hit = result["hits"][0]
    assert hit["hard"]["clause_key"] == "第一条"
    assert "甲方委托乙方" in hit["text"]
    assert hit["citation"]["label"].startswith("第一条")
    assert hit["citation"]["labels"]["block"] == "b_2-b_3"
    assert hit["hard"]["block_id"] == "b_2"
    assert hit["hard"]["char"] == [5, 43]
    assert hit["hard"]["line"]["start"] == 2
    assert hit["hard"]["line"]["end"] == 3
    assert hit["citation"]["labels"]["package_line"] == "sample.docx:L2-3"
    assert hit["citation"]["span"]["start"] == {
        "page": 1,
        "char": 5,
        "line": 2,
        "block_id": "b_2",
    }
    assert hit["citation"]["span"]["end"] == {
        "page": 1,
        "char": 43,
        "line": 3,
        "block_id": "b_3",
    }
    assert hit["hard"]["line"]["source"] is None


def test_locate_real_docx_char_maps_body_span() -> None:
    pkg = _docx_pkg()
    body = locate(pkg, char=[14, 43])
    assert body["status"] == "exact"
    assert body["hits"][0]["text"].startswith("甲方委托")
    snippet = locate(pkg, char=[22, 28])
    assert snippet["status"] == "exact"
    assert snippet["hits"][0]["text"] == "软件开发服务"
    assert snippet["hits"][0]["soft"]["quote"]["exact"] == "软件开发服务"
    spanned = locate(pkg, char=[5, 43])
    assert spanned["hits"][0]["hard"]["line"]["start"] == 2
    assert spanned["hits"][0]["hard"]["line"]["end"] == 3
    assert spanned["hits"][0]["citation"]["labels"]["package_line"] == "sample.docx:L2-3"


def test_locate_real_docx_orphan_slot_does_not_split_hit() -> None:
    pkg = _docx_pkg()
    result = locate(pkg, exact="采购")
    assert result["status"] == "exact"
    assert result["count"] == 1
    hit = result["hits"][0]
    assert hit["hard"].get("clause_key") != "block:b_1"
    assert hit["text"] == "采购" or hit["soft"]["quote"]["exact"] == "采购"


def test_locate_slot_substring_keeps_exact_quote() -> None:
    pkg = _docx_pkg()
    result = locate(pkg, exact="合同", clause_key="采购合同")
    assert result["status"] == "exact"
    hit = result["hits"][0]
    assert hit["soft"]["quote"]["exact"] == "合同"
    assert hit["text"] == "合同"


def test_locate_invalid_char_range_is_rejected() -> None:
    pkg = _pdfish_pkg()
    inverted = locate(pkg, char=[11, 4])
    assert inverted["ok"] is False
    empty = locate(pkg, char=[0, 0])
    assert empty["ok"] is False
    non_int = locate(pkg, char=["a", "b"])  # type: ignore[arg-type]
    assert non_int["ok"] is False


def test_locate_combined_selectors_intersect() -> None:
    pkg = _pdfish_pkg()
    mismatch = locate(pkg, exact="验收后三十日内", char=[0, 3])
    assert mismatch["status"] == "unresolved"
    missing_slot = locate(pkg, exact="验收后三十日内", slot_id="missing")
    assert missing_slot["status"] == "unresolved"


def test_locate_duplicate_quote_without_char_stays_ambiguous() -> None:
    pkg = {
        "package_id": "pkg_nochar",
        "document": {"source": "a.docx", "format": "docx", "pages": 1, "page_map": []},
        "blocks": [],
        "clauses": [
            {"key": "1", "text": "付款 条款甲 付款", "spans": [{"page": 1}]},
        ],
        "slots": [],
    }
    result = locate(pkg, exact="付款")
    assert result["status"] == "ambiguous"
    assert result["count"] >= 2


def test_locate_lookup_helpers_on_real_docx() -> None:
    from contractpack.anchors import locate_lookup as lookup

    pkg = _docx_pkg()
    assert lookup.find_clause(pkg, "missing") is None
    assert lookup.find_block(pkg, "missing") is None
    slot = (pkg.get("slots") or [])[0]
    found = lookup.find_slot_by_hit(pkg, {"slot_id": slot["id"]}, str(slot.get("value") or ""))
    assert found is not None
    assert found["id"] == slot["id"]
    block = lookup.find_block(pkg, "b_3")
    assert block is not None
    assert lookup.clause_key_for_block(pkg, block) == "第一条"
    haystack, idx = lookup.slot_haystack(pkg, slot, str(slot.get("value") or ""))
    assert idx >= 0
    assert str(slot.get("value") or "") in haystack
    span = {"page": 1, "char": [14, 20]}
    assert lookup.block_id_for_span(pkg, span) == "b_3"


def test_locate_txt_package_line_is_not_source_line(tmp_path: Path) -> None:
    src = tmp_path / "blank_gap.txt"
    src.write_text(
        "第一行标题\n\n甲方委托乙方提供工程技术服务，服务期限至验收合格之日止。\n",
        encoding="utf-8",
    )
    eng = Engine.from_config(no_model=True)
    eng.settings = replace(
        eng.settings,
        route=replace(eng.settings.route, pdf_geometry="off"),
    )
    pkg = eng.package(eng.parse(src), units=False)
    result = locate(pkg, exact="工程技术服务")
    assert result["status"] == "exact"
    hit = result["hits"][0]
    source_line = next(
        i
        for i, line in enumerate(src.read_text(encoding="utf-8").splitlines(), 1)
        if "工程技术服务" in line
    )
    assert source_line == 3
    assert hit["hard"]["line"]["start"] == 2
    assert hit["hard"]["line"]["end"] == 2
    assert hit["hard"]["line"]["source"] is None
    assert hit["citation"]["labels"]["package_line"] == "blank_gap.txt:L2"
    assert hit["citation"]["labels"]["file_page"] == "blank_gap.txt:p1"


def test_locate_pdf_later_span_keeps_real_page() -> None:
    pkg = _pdf_pkg()
    target = None
    for clause in pkg.get("clauses") or []:
        for span in clause.get("spans") or []:
            quote = (span.get("quote") or {}).get("exact") or ""
            if span.get("page") == 2 and quote:
                target = (clause, span, quote)
                break
        if target:
            break
    assert target is not None
    _clause, span, quote = target
    result = locate(pkg, exact=quote)
    assert result["hits"]
    pages = {h["hard"].get("page") for h in result["hits"]}
    assert 2 in pages
    page1 = locate(pkg, exact=quote, page=1)
    if page1["hits"]:
        assert all(h["hard"].get("page") == 1 for h in page1["hits"])
        assert all(h["soft"]["quote"]["exact"] == quote or quote in h["text"] for h in page1["hits"])
    page2 = locate(pkg, exact=quote, page=2)
    assert page2["hits"]
    assert all(h["hard"].get("page") == 2 for h in page2["hits"])
    assert span.get("char")
    by_char = locate(pkg, char=list(span["char"]))
    assert by_char["hits"]
    assert by_char["hits"][0]["hard"]["page"] == 2
    assert quote[:4] in by_char["hits"][0]["text"]

    clause_hit = locate(pkg, clause_key="auto.3")["hits"][0]
    pages = {s.get("page") for s in next(c for c in pkg["clauses"] if c["key"] == "auto.3")["spans"]}
    if len(pages) > 1:
        assert "page_char" not in clause_hit["citation"]["labels"]
        assert clause_hit["citation"]["labels"]["file_char"].startswith("sample_text.pdf:")
        assert clause_hit["hard"]["line"]["start"] < clause_hit["hard"]["line"]["end"]
        assert clause_hit["citation"]["span"]["start"]["page"] == 1
        assert clause_hit["citation"]["span"]["end"]["page"] == 2
        assert clause_hit["hard"]["page"] == 1
        assert clause_hit["hard"]["page_end"] == 2
    page2 = locate(pkg, clause_key="auto.3", page=2)["hits"][0]
    assert page2["hard"]["page"] == 2
    page2_chars = [
        s["char"]
        for s in next(c for c in pkg["clauses"] if c["key"] == "auto.3")["spans"]
        if s.get("page") == 2
    ]
    assert page2["hard"]["char"][0] == min(c[0] for c in page2_chars)
    assert page2["hard"]["char"][1] == max(c[1] for c in page2_chars)
    assert page2["citation"]["labels"]["page_char"].startswith("p2:")
    if len(pages) > 1:
        page1 = locate(pkg, clause_key="auto.3", page=1)["hits"][0]
        full = locate(pkg, clause_key="auto.3")["hits"][0]
        assert page1["hard"]["char"][1] - page1["hard"]["char"][0] < full["hard"]["char"][1] - full["hard"]["char"][0]
        assert len(page1["text"]) < len(full["text"])
        assert page1["soft"]["quote"]["exact"] == page1["text"][: len(page1["soft"]["quote"]["exact"])]
        assert page1["text"] in full["text"]
        assert len(page2["text"]) < len(full["text"])
        assert page2["text"] in full["text"]
        noblocks = {**pkg, "blocks": []}
        bare = locate(noblocks, clause_key="auto.3")["hits"][0]
        assert bare["hard"]["char"] == full["hard"]["char"]
        assert bare["hard"]["page"] == 1
        assert bare["hard"]["page_end"] == 2
        assert bare["citation"]["span"]["start"]["page"] == 1
        assert bare["citation"]["span"]["end"]["page"] == 2
        assert "page_char" not in bare["citation"]["labels"]
        assert bare["citation"]["label"] == "auto.3 · p1-2"
