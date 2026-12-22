"""Observe dashboard pack / settings / active-run HTTP APIs."""

from __future__ import annotations

import json
import threading
import time
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

from contractpack.observe.web import (
    ObserveHandler,
    ObserveSession,
    STATIC_DIR,
    make_run_out_rel,
    safe_stem,
)


def _start(session: ObserveSession) -> tuple[ThreadingHTTPServer, int]:
    handler = partial(ObserveHandler, session=session)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _req(port: int, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=body, headers=headers or {})
    res = conn.getresponse()
    raw = res.read()
    conn.close()
    data = json.loads(raw.decode()) if raw else {}
    return res.status, data


def test_safe_stem_sanitizes() -> None:
    assert safe_stem("My Contract (v1).docx") == "My_Contract_v1"
    assert safe_stem("../../../etc/passwd") == "passwd"
    assert safe_stem("法务小助手采购合同.docx") == "法务小助手采购合同"


def test_make_run_out_rel_layout() -> None:
    from datetime import datetime, timezone

    when = datetime(2026, 12, 8, 19, 55, tzinfo=timezone.utc)
    rel = make_run_out_rel("法务合同.docx", "abc123def456", when=when)
    assert rel == "2026-12-08/法务合同/abc123def456"


def test_settings_snapshot_unaffected_for_running_job(tmp_path: Path) -> None:
    session = ObserveSession(out_dir=tmp_path)
    session.profile = None
    session.models_enabled = False
    # Pretend a job is already running with snapshot models_enabled=False
    from contractpack.observe.web import PackJob

    job = PackJob(
        id="job1",
        filename="a.docx",
        source_path=str(tmp_path / "a.docx"),
        out_rel="runs/a",
        status="running",
        profile=None,
        models_enabled=False,
    )
    session.jobs.append(job)

    server, port = _start(session)
    try:
        status, before = _req(port, "GET", "/api/settings")
        assert status == 200
        assert before["models_enabled"] is False
        assert before["jobs"][0]["models_enabled"] is False

        status, after = _req(
            port,
            "PUT",
            "/api/settings",
            body=json.dumps({"models_enabled": True, "profile": ""}).encode(),
            headers={"Content-Type": "application/json"},
        )
        assert status == 200
        assert after["models_enabled"] is True
        # Running job keeps enqueue-time snapshot
        assert after["jobs"][0]["models_enabled"] is False
        assert after["jobs"][0]["status"] == "running"
    finally:
        server.shutdown()
        server.server_close()


def test_list_runs_discovers_dated_and_legacy_layouts(tmp_path: Path) -> None:
    root = tmp_path / "output"
    dated = root / "2026-12-08" / "法务合同" / "abc123def456"
    legacy = root / "runs" / "old_doc"
    dash_legacy = root / "dashboard" / "runs" / "dash_doc"
    for path, pid, source in (
        (dated, "pkg_dated", "法务合同.docx"),
        (legacy, "pkg_legacy", "old.docx"),
        (dash_legacy, "pkg_dash", "dash.docx"),
    ):
        path.mkdir(parents=True)
        (path / "contract-package.json").write_text(
            json.dumps(
                {
                    "package_id": pid,
                    "package_hash": "d" * 64,
                    "run": {"run_id": "r", "model_runs": []},
                    "document": {
                        "source": source,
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

    session = ObserveSession(out_dir=root)
    server, port = _start(session)
    try:
        status, runs = _req(port, "GET", "/api/runs")
        assert status == 200
        rels = {r["rel"] for r in runs["runs"]}
        assert "2026-12-08/法务合同/abc123def456" in rels
        assert "runs/old_doc" in rels
        assert "dashboard/runs/dash_doc" in rels

        status, switched = _req(
            port,
            "POST",
            "/api/active-run",
            body=json.dumps({"rel": "runs/dash_doc"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        assert status == 200
        assert switched["ok"] is True
        assert switched["active_run"] == "dashboard/runs/dash_doc"
    finally:
        server.shutdown()
        server.server_close()


def test_list_runs_exposes_source_name_and_created_at(tmp_path: Path) -> None:
    """Run switcher needs human labels: filename title + timestamp subtitle."""
    root = tmp_path / "output"
    dated = root / "2026-12-08" / "法务合同" / "abc123def456"
    dated.mkdir(parents=True)
    (dated / "contract-package.json").write_text(
        json.dumps(
            {
                "package_id": "pkg_ui",
                "package_hash": "e" * 64,
                "run": {
                    "run_id": "r1",
                    "started_at": "2026-12-08T19:55:16+08:00",
                    "model_runs": [],
                },
                "document": {
                    "source": "/tmp/uploads/法务小助手采购合同.docx",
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

    session = ObserveSession(out_dir=root)
    server, port = _start(session)
    try:
        status, payload = _req(port, "GET", "/api/runs")
        assert status == 200
        by_rel = {r["rel"]: r for r in payload["runs"]}
        entry = by_rel["2026-12-08/法务合同/abc123def456"]
        assert entry["source_name"] == "法务小助手采购合同.docx"
        assert entry["created_at"] == "2026-12-08T19:55:16+08:00"
        assert entry["label"] == "法务小助手采购合同.docx"
    finally:
        server.shutdown()
        server.server_close()


def test_list_runs_history_aliases_dashboard_runs(tmp_path: Path) -> None:
    """History may store runs/X while discovery finds dashboard/runs/X."""
    from contractpack.observe.history import RunHistoryStore

    root = tmp_path / "output"
    dash = root / "dashboard" / "runs" / "upload_2"
    dash.mkdir(parents=True)
    (dash / "contract-package.json").write_text(
        json.dumps(
            {
                "package_id": "pkg_dash",
                "package_hash": "f" * 64,
                "run": {"run_id": "r", "started_at": "2026-12-08T19:50:00+08:00", "model_runs": []},
                "document": {
                    "source": "/tmp/df585775103c4f92a58c61a5f9d6add4_法务小助手采购合同.docx",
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
    hist = RunHistoryStore(root / "history.sqlite")
    hist.start(
        source_name="法务小助手采购合同.docx",
        source_path="/tmp/upload.docx",
        out_root=str(dash.resolve()),
        out_rel="runs/upload_2",
        profile="@alibailian::qwen3.5-27b",
        models_enabled=True,
        history_id="hist1",
    )
    hist.finish("hist1", status="done")

    session = ObserveSession(out_dir=root, history=hist)
    server, port = _start(session)
    try:
        status, payload = _req(port, "GET", "/api/runs")
        assert status == 200
        by_rel = {r["rel"]: r for r in payload["runs"]}
        entry = by_rel["dashboard/runs/upload_2"]
        assert entry["source_name"] == "法务小助手采购合同.docx"
        assert entry["label"] == "法务小助手采购合同.docx"
        assert entry["profile"] == "@alibailian::qwen3.5-27b"
        assert entry["models_enabled"] is True
    finally:
        server.shutdown()
        server.server_close()


def test_active_run_switches_package(tmp_path: Path) -> None:
    root = tmp_path / "out"
    run_a = root / "runs" / "doc_a"
    run_b = root / "runs" / "doc_b"
    run_a.mkdir(parents=True)
    run_b.mkdir(parents=True)

    def write_pkg(path: Path, pid: str, source: str) -> None:
        (path / "contract-package.json").write_text(
            json.dumps(
                {
                    "package_id": pid,
                    "package_hash": "a" * 64,
                    "run": {"run_id": "r", "model_runs": []},
                    "document": {
                        "source": source,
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

    write_pkg(run_a, "pkg_a", "a.docx")
    write_pkg(run_b, "pkg_b", "b.docx")

    session = ObserveSession(out_dir=root)
    server, port = _start(session)
    try:
        status, runs = _req(port, "GET", "/api/runs")
        assert status == 200
        rels = {r["rel"] for r in runs["runs"]}
        assert "runs/doc_a" in rels
        assert "runs/doc_b" in rels

        status, switched = _req(
            port,
            "POST",
            "/api/active-run",
            body=json.dumps({"rel": "runs/doc_b"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        assert status == 200
        assert switched["active_run"] == "runs/doc_b"

        status, pkg = _req(port, "GET", "/api/package")
        assert status == 200
        assert pkg["ok"] is True
        assert pkg["package_id"] == "pkg_b"
        assert pkg["source"] == "b.docx"
    finally:
        server.shutdown()
        server.server_close()


def test_pack_multipart_writes_runs_dirs(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "out"
    root.mkdir()
    session = ObserveSession(out_dir=root)

    calls: list[dict] = []

    def fake_run_to_dir(path, out_dir, **kwargs):
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        pkg = {
            "package_id": f"pkg_{Path(path).stem}",
            "package_hash": "b" * 64,
            "run": {"run_id": "run_x", "model_runs": []},
            "document": {
                "source": Path(path).name,
                "format": "docx",
                "pages": 1,
                "quality": {"tier": "B"},
            },
            "blocks": [],
            "clauses": [{"key": "c1"}],
            "slots": [],
            "relations": [],
            "units": [],
            "ledger": {},
        }
        (out / "contract-package.json").write_text(json.dumps(pkg), encoding="utf-8")
        (out / "trace").mkdir(exist_ok=True)
        (out / "trace" / "events.jsonl").write_text(
            json.dumps({"type": "run_finished", "ts": "2026-12-08T10:00:00.000+08:00", "run_id": "run_x"})
            + "\n",
            encoding="utf-8",
        )
        calls.append({"path": str(path), "out": str(out), **kwargs})
        return pkg

    session._run_to_dir = fake_run_to_dir
    session.models_enabled = True
    session.profile = None

    server, port = _start(session)
    try:
        boundary = "----cpboundary"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="alpha.docx"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
            f"AAA\r\n"
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="beta.docx"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
            f"BBB\r\n"
            f"--{boundary}--\r\n"
        ).encode()

        status, packed = _req(
            port,
            "POST",
            "/api/pack",
            body=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        assert status == 200, packed
        assert packed["ok"] is True
        assert len(packed["job_ids"]) == 2
        # Fixed layout: YYYY-MM-DD/<filename>/<task_id>
        active_parts = Path(packed["active_run"]).parts
        assert len(active_parts) == 3
        assert active_parts[1] == "alpha"
        assert active_parts[2] == packed["job_ids"][0]

        # Wait for serial worker
        deadline = time.time() + 5
        while time.time() < deadline:
            _, settings = _req(port, "GET", "/api/settings")
            summary = settings["job_summary"]
            if summary["done"] + summary["error"] == 2:
                break
            time.sleep(0.05)
        else:
            raise AssertionError(f"jobs did not finish: {settings}")

        assert len(calls) == 2
        assert calls[0]["no_model"] is False
        assert calls[0]["sets"] == ["parse.models=auto"]
        assert calls[0]["units"] is True
        assert (root / packed["jobs"][0]["out_rel"] / "contract-package.json").is_file()
        assert (root / packed["jobs"][1]["out_rel"] / "contract-package.json").is_file()

        # Order preserved; leaf dir is task id, parent is filename stem
        assert Path(calls[0]["out"]).name == packed["job_ids"][0]
        assert Path(calls[0]["out"]).parent.name == "alpha"
        assert Path(calls[1]["out"]).name == packed["job_ids"][1]
        assert Path(calls[1]["out"]).parent.name == "beta"

        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/")
        res = conn.getresponse()
        html = res.read().decode()
        conn.close()
        assert res.status == 200
        assert "CONTRACTPACK" in html
        assert (STATIC_DIR / "dashboard.html").is_file()
    finally:
        server.shutdown()
        server.server_close()


def test_active_run_rejects_path_escape(tmp_path: Path) -> None:
    root = tmp_path / "out"
    sibling = tmp_path / "out_evil"
    root.mkdir()
    sibling.mkdir()
    (sibling / "contract-package.json").write_text(
        json.dumps(
            {
                "package_id": "evil",
                "package_hash": "c" * 64,
                "run": {"run_id": "r", "model_runs": []},
                "document": {"source": "x.docx", "format": "docx", "pages": 1, "quality": {"tier": "A"}},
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
    session = ObserveSession(out_dir=root)
    server, port = _start(session)
    try:
        status, body = _req(
            port,
            "POST",
            "/api/active-run",
            body=json.dumps({"rel": "../out_evil"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        assert status == 400
        assert body["ok"] is False
    finally:
        server.shutdown()
        server.server_close()


def test_pack_rejects_extensionless(tmp_path: Path) -> None:
    session = ObserveSession(out_dir=tmp_path)
    server, port = _start(session)
    try:
        boundary = "----cpboundary2"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="noext"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
            f"AAA\r\n"
            f"--{boundary}--\r\n"
        ).encode()
        status, packed = _req(
            port,
            "POST",
            "/api/pack",
            body=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        assert status == 400
        assert packed["ok"] is False
    finally:
        server.shutdown()
        server.server_close()


def test_dashboard_route_served(tmp_path: Path) -> None:
    session = ObserveSession(out_dir=tmp_path)
    server, port = _start(session)
    try:
        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/dashboard.html")
        res = conn.getresponse()
        html = res.read().decode()
        conn.close()
        assert res.status == 200
        assert "CONTRACTPACK" in html
        assert "ContractPack Dashboard" in html
    finally:
        server.shutdown()
        server.server_close()
