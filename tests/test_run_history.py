"""SQLite run history store."""

from __future__ import annotations

import json
import threading
import time
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

from contractpack.observe.history import RunHistoryStore, default_history_path
from contractpack.observe.web import ObserveHandler, ObserveSession


def test_default_history_path_under_output(tmp_path: Path) -> None:
    output = tmp_path / "workspace" / "output"
    dash = output / "dashboard"
    run = dash / "runs" / "alpha"
    run.mkdir(parents=True)
    assert default_history_path(run) == output / "history.sqlite"
    assert default_history_path(dash) == output / "history.sqlite"
    assert default_history_path(output) == output / "history.sqlite"


def test_history_start_finish_list(tmp_path: Path) -> None:
    db = tmp_path / "history.sqlite"
    store = RunHistoryStore(db)
    hid = store.start(
        source_name="a.docx",
        source_path="/tmp/a.docx",
        out_root=tmp_path / "out",
        out_rel="runs/a",
        profile="qwen",
        models_enabled=True,
    )
    assert store.count() == 1
    store.finish(hid, status="done", package_id="pkg_1", clauses=3, pages=1)
    rows = store.list()
    assert len(rows) == 1
    assert rows[0].status == "done"
    assert rows[0].package_id == "pkg_1"
    assert rows[0].clauses == 3
    assert rows[0].models_enabled is True
    assert rows[0].profile == "qwen"


def test_observe_pack_writes_history(tmp_path: Path) -> None:
    root = tmp_path / "workspace" / "output" / "dashboard"
    root.mkdir(parents=True)
    session = ObserveSession(out_dir=root)

    def fake_run_to_dir(path, out_dir, **kwargs):
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        pkg = {
            "package_id": "pkg_hist",
            "package_hash": "d" * 64,
            "run": {"run_id": "run_h", "model_runs": [{"task": "x"}]},
            "document": {
                "source": Path(path).name,
                "format": "docx",
                "pages": 2,
                "quality": {"tier": "A"},
            },
            "blocks": [],
            "clauses": [{}, {}],
            "slots": [{}],
            "relations": [],
            "units": [{}, {}, {}],
            "ledger": {},
        }
        (out / "contract-package.json").write_text(json.dumps(pkg), encoding="utf-8")
        return pkg

    session._run_to_dir = fake_run_to_dir
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(ObserveHandler, session=session))
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        boundary = "----hist"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="hist.docx"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
            f"X\r\n"
            f"--{boundary}--\r\n"
        ).encode()
        conn = HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request(
            "POST",
            "/api/pack",
            body=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        res = conn.getresponse()
        packed = json.loads(res.read().decode())
        assert res.status == 200, packed

        deadline = time.time() + 5
        while time.time() < deadline:
            conn.request("GET", "/api/history")
            hist = json.loads(conn.getresponse().read().decode())
            if hist.get("total", 0) >= 1 and hist["items"][0]["status"] == "done":
                break
            time.sleep(0.05)
        else:
            raise AssertionError(hist)

        assert hist["items"][0]["source_name"] == "hist.docx"
        assert hist["items"][0]["package_id"] == "pkg_hist"
        assert hist["items"][0]["clauses"] == 2
        assert (tmp_path / "workspace" / "output" / "history.sqlite").is_file()
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
