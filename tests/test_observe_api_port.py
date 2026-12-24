"""Service API port vs dashboard UI port share one observe session."""

from __future__ import annotations

import json
import threading
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

from contractpack.observe.web import ObserveHandler, ObserveSession


def _start(session: ObserveSession, *, api_only: bool) -> tuple[ThreadingHTTPServer, int]:
    handler = partial(ObserveHandler, session=session, api_only=api_only)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _get(port: int, path: str) -> tuple[int, bytes, str]:
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", path)
    res = conn.getresponse()
    raw = res.read()
    ctype = res.getheader("Content-Type") or ""
    conn.close()
    return res.status, raw, ctype


def test_api_port_serves_health_and_api_not_dashboard(tmp_path: Path) -> None:
    session = ObserveSession(out_dir=tmp_path)
    ui_server, ui_port = _start(session, api_only=False)
    api_server, api_port = _start(session, api_only=True)
    try:
        ui_status, ui_body, ui_type = _get(ui_port, "/dashboard.html")
        assert ui_status == 200
        assert "text/html" in ui_type
        assert b"dashboard" in ui_body.lower() or b"<html" in ui_body.lower()

        api_dash_status, api_dash_body, api_dash_type = _get(api_port, "/dashboard.html")
        assert api_dash_status == 404
        assert "json" in api_dash_type
        assert json.loads(api_dash_body.decode())["ok"] is False

        for sneaky in ("/api/../dashboard.html", "/api/%2e%2e/dashboard.html", "/api/..%2fdashboard.html"):
            sneak_status, sneak_body, sneak_type = _get(api_port, sneaky)
            assert sneak_status == 404, sneaky
            assert "json" in sneak_type
            assert json.loads(sneak_body.decode())["ok"] is False

        health_status, health_body, health_type = _get(api_port, "/health")
        assert health_status == 200
        assert "json" in health_type
        health = json.loads(health_body.decode())
        assert health["ok"] is True
        assert health["service"] == "contractpack"

        ui_runs_status, ui_runs_body, _ = _get(ui_port, "/api/runs")
        api_runs_status, api_runs_body, _ = _get(api_port, "/api/runs")
        assert ui_runs_status == 200
        assert api_runs_status == 200
        assert json.loads(ui_runs_body.decode()) == json.loads(api_runs_body.decode())
    finally:
        ui_server.shutdown()
        ui_server.server_close()
        api_server.shutdown()
        api_server.server_close()
