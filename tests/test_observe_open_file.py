"""Observe dashboard open-file: OS-open staged uploads, including legacy .doc."""

from __future__ import annotations

import json
import threading
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from contractpack.observe.web import ObserveHandler, ObserveSession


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


def _multipart(filename: str, payload: bytes, field: str = "files") -> tuple[bytes, str]:
    boundary = "----cpopenfile"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + payload + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def test_open_upload_allows_legacy_doc(tmp_path: Path) -> None:
    session = ObserveSession(out_dir=tmp_path)
    blob = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32
    with patch("contractpack.observe.web.open_with_local_app") as opener:
        result = session.open_upload("附件1-技术服务.doc", blob)

    assert result["ok"] is True, result
    assert result["filename"] == "附件1-技术服务.doc"
    staged = Path(result["path"])
    assert staged.is_file()
    assert staged.suffix.lower() == ".doc"
    assert staged.read_bytes() == blob
    opener.assert_called_once_with(staged)


def test_open_upload_still_rejects_html(tmp_path: Path) -> None:
    session = ObserveSession(out_dir=tmp_path)
    with patch("contractpack.observe.web.open_with_local_app") as opener:
        result = session.open_upload("note.html", b"<html></html>")

    assert result["ok"] is False
    assert result["error"] == "unsupported open type: .html"
    opener.assert_not_called()


def test_open_file_http_allows_legacy_doc(tmp_path: Path) -> None:
    session = ObserveSession(out_dir=tmp_path)
    server, port = _start(session)
    blob = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1legacy-doc"
    body, content_type = _multipart("附件1-技术服务.doc", blob)
    try:
        with patch("contractpack.observe.web.open_with_local_app") as opener:
            status, data = _req(
                port,
                "POST",
                "/api/open-file",
                body=body,
                headers={"Content-Type": content_type},
            )
        assert status == 200, data
        assert data["ok"] is True
        staged = Path(data["path"])
        assert staged.is_file()
        assert staged.suffix.lower() == ".doc"
        opener.assert_called_once()
    finally:
        server.shutdown()
        server.server_close()
