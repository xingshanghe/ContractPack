"""Observe dashboard pack / settings / active-run HTTP APIs."""

from __future__ import annotations

import json
import threading
import time
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

from contractpack.observe.web import ObserveHandler, ObserveSession, STATIC_DIR, safe_stem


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
        assert packed["active_run"].startswith("runs/")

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
        assert calls[0]["sets"] == ["parse.models=true"]
        assert calls[0]["units"] is True
        assert (root / "runs" / "alpha" / "contract-package.json").is_file()
        assert (root / "runs" / "beta" / "contract-package.json").is_file()

        # Order preserved
        assert Path(calls[0]["out"]).name == "alpha"
        assert Path(calls[1]["out"]).name == "beta"

        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/")
        res = conn.getresponse()
        html = res.read().decode()
        conn.close()
        assert res.status == 200
        assert "DASHBOARD" in html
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
        assert "CONTRACTPACK · DASHBOARD" in html
    finally:
        server.shutdown()
        server.server_close()
