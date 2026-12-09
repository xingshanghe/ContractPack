"""Flame spans + observe web API."""

from __future__ import annotations

import json
import threading
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

from contractpack.observe.spans import build_spans, load_events
from contractpack.observe.web import ObserveHandler, ObserveSession, STATIC_DIR


def test_build_spans_pairs_stages_and_models() -> None:
    events = [
        {"type": "run_started", "ts": "2026-12-08T10:00:00.000+08:00", "run_id": "run_x"},
        {"type": "stage_started", "ts": "2026-12-08T10:00:00.000+08:00", "run_id": "run_x", "stage": "S3"},
        {
            "type": "model_started",
            "ts": "2026-12-08T10:00:01.000+08:00",
            "data": {"task": "is_heading", "unit_id": "b_1", "attempt": 1, "model": "qwen3:4b"},
        },
        {
            "type": "model_finished",
            "ts": "2026-12-08T10:00:03.000+08:00",
            "data": {
                "task": "is_heading",
                "unit_id": "b_1",
                "attempt": 1,
                "model": "qwen3:4b",
                "status": "abstained",
            },
        },
        {
            "type": "stage_finished",
            "ts": "2026-12-08T10:00:04.000+08:00",
            "run_id": "run_x",
            "stage": "S3",
            "data": {"clauses": 2},
        },
    ]
    result = build_spans(events)
    assert result["run_id"] == "run_x"
    assert result["duration_ms"] == 4000
    kinds = {s["kind"] for s in result["spans"]}
    assert kinds == {"stage", "model"}
    model = next(s for s in result["spans"] if s["kind"] == "model")
    assert model["status"] == "abstained"
    assert model["end_ms"] - model["start_ms"] == 2000
    stage = next(s for s in result["spans"] if s["kind"] == "stage")
    assert stage["label"] == "S3"
    assert stage["data"]["clauses"] == 2


def test_spans_from_real_events_if_present() -> None:
    path = Path("workspace/output/qwen_docx/trace/events.jsonl")
    if not path.is_file():
        path = Path("out_qwen_docx/trace/events.jsonl")
    if not path.is_file():
        return
    events = load_events(path)
    result = build_spans(events)
    assert result["event_count"] == len(events)
    assert result["spans"]
    assert any(s["kind"] == "stage" for s in result["spans"])


def test_observe_http_api(tmp_path: Path) -> None:
    assert (STATIC_DIR / "dashboard.html").is_file()
    out = tmp_path / "out"
    (out / "trace").mkdir(parents=True)
    events = [
        {"type": "run_started", "ts": "2026-12-08T10:00:00.000+08:00", "run_id": "run_web"},
        {"type": "stage_started", "ts": "2026-12-08T10:00:00.000+08:00", "stage": "S0"},
        {"type": "stage_finished", "ts": "2026-12-08T10:00:00.500+08:00", "stage": "S0"},
        {
            "type": "run_finished",
            "ts": "2026-12-08T10:00:01.000+08:00",
            "run_id": "run_web",
            "data": {"package_id": "pkg_x"},
        },
    ]
    (out / "trace" / "events.jsonl").write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8"
    )
    (out / "contract-package.json").write_text(
        json.dumps(
            {
                "package_id": "pkg_x",
                "package_hash": "a" * 64,
                "run": {"run_id": "run_web", "model_runs": []},
                "document": {
                    "source": "t.docx",
                    "format": "docx",
                    "pages": 1,
                    "quality": {"tier": "A"},
                },
                "blocks": [],
                "clauses": [],
                "slots": [],
                "relations": [],
                "units": [],
                "ledger": {},
            }
        ),
        encoding="utf-8",
    )

    session = ObserveSession(out_dir=out)
    handler = partial(ObserveHandler, session=session)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/spans")
        res = conn.getresponse()
        body = json.loads(res.read().decode())
        assert res.status == 200
        assert body["run_id"] == "run_web"
        assert body["spans"]

        conn.request("GET", "/api/package")
        pkg = json.loads(conn.getresponse().read().decode())
        assert pkg["ok"] is True
        assert pkg["package_id"] == "pkg_x"

        conn.request("GET", "/")
        page = conn.getresponse()
        html = page.read().decode()
        assert page.status == 200
        assert "ContractPack" in html
        assert "Dashboard" in html or "dashboard" in html.lower()

        conn.request("GET", "/dashboard.html")
        dash = conn.getresponse()
        dash_html = dash.read().decode()
        assert dash.status == 200
        assert "ContractPack Dashboard" in dash_html
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
