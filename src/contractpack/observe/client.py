"""HTTP client for a running ``contractpack observe ui`` server (session ops)."""

from __future__ import annotations

import json
import mimetypes
import uuid
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse


class ObserveClientError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, payload: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.payload = payload


class ObserveClient:
    """Thin stdlib client for observe ``/api/*`` endpoints."""

    def __init__(self, base_url: str = "http://127.0.0.1:8765", *, timeout: float = 60.0) -> None:
        parsed = urlparse(base_url.rstrip("/"))
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError(f"invalid base_url: {base_url}")
        self.scheme = parsed.scheme
        self.host = parsed.hostname
        self.port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self.prefix = (parsed.path or "").rstrip("/")
        self.timeout = timeout

    def _connect(self) -> HTTPConnection:
        if self.scheme == "https":
            return HTTPSConnection(self.host, self.port, timeout=self.timeout)
        return HTTPConnection(self.host, self.port, timeout=self.timeout)

    def request(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        query: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        url_path = path if path.startswith("/") else f"/{path}"
        if self.prefix:
            url_path = f"{self.prefix}{url_path}"
        if query:
            qs = urlencode({k: v for k, v in query.items() if v is not None})
            if qs:
                url_path = f"{url_path}?{qs}"
        hdrs = dict(headers or {})
        conn = self._connect()
        try:
            conn.request(method.upper(), url_path, body=body, headers=hdrs)
            res = conn.getresponse()
            raw = res.read()
            status = res.status
        finally:
            conn.close()
        if not raw:
            return status, {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            data = {"ok": False, "error": "non-JSON response", "raw": raw.decode("utf-8", errors="replace")}
        return status, data

    def get(self, path: str, **query: Any) -> dict[str, Any]:
        status, data = self.request("GET", path, query=query or None)
        return self._ensure(status, data)

    def put_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        status, data = self.request(
            "PUT",
            path,
            body=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        return self._ensure(status, data)

    def post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        status, data = self.request(
            "POST",
            path,
            body=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        return self._ensure(status, data)

    def post_multipart(self, path: str, files: list[tuple[str, Path]]) -> dict[str, Any]:
        boundary = f"----ContractPackBoundary{uuid.uuid4().hex}"
        chunks: list[bytes] = []
        for field_name, file_path in files:
            target = Path(file_path)
            data = target.read_bytes()
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            chunks.append(f"--{boundary}\r\n".encode())
            chunks.append(
                (
                    f'Content-Disposition: form-data; name="{field_name}"; '
                    f'filename="{target.name}"\r\n'
                    f"Content-Type: {ctype}\r\n\r\n"
                ).encode()
            )
            chunks.append(data)
            chunks.append(b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode())
        body = b"".join(chunks)
        status, data = self.request(
            "POST",
            path,
            body=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        return self._ensure(status, data)

    @staticmethod
    def _ensure(status: int, data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ObserveClientError("unexpected response type", status=status, payload=data)
        if status >= 400 or data.get("ok") is False:
            raise ObserveClientError(
                str(data.get("error") or f"HTTP {status}"),
                status=status,
                payload=data,
            )
        return data

    # --- Convenience wrappers matching dashboard ops ---

    def settings(self) -> dict[str, Any]:
        return self.get("/api/settings")

    def update_settings(self, **kwargs: Any) -> dict[str, Any]:
        return self.put_json("/api/settings", kwargs)

    def jobs(self) -> dict[str, Any]:
        return self.get("/api/jobs")

    def runs(self) -> dict[str, Any]:
        return self.get("/api/runs")

    def set_active_run(self, rel: str | None) -> dict[str, Any]:
        return self.post_json("/api/active-run", {"rel": rel or ""})

    def history(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return self.get("/api/history", limit=limit, offset=offset)

    def pack(self, paths: list[str | Path]) -> dict[str, Any]:
        files = [("file", Path(p)) for p in paths]
        return self.post_multipart("/api/pack", files)

    def open_file(self, path: str | Path) -> dict[str, Any]:
        return self.post_multipart("/api/open-file", [("file", Path(path))])

    def locate(self, **query: Any) -> dict[str, Any]:
        char = query.get("char")
        if isinstance(char, (list, tuple)) and len(char) == 2:
            query = {**query, "char": f"{int(char[0])},{int(char[1])}"}
        return self.get("/api/locate", **query)
