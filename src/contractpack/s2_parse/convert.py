"""Optional LibreOffice conversion for legacy .doc (never required)."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path


def find_libreoffice() -> str | None:
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    return None


def try_convert_doc_to_docx(blob: bytes, *, timeout_s: float = 120.0) -> bytes | None:
    """
    Best-effort .doc → DOCX via LibreOffice.

    Returns None when LibreOffice is missing or conversion fails.
    Callers must fall back silently (OLE extract) — do not surface LO to users.
    """
    soffice = find_libreoffice()
    if soffice is None:
        return None

    with tempfile.TemporaryDirectory(prefix="contractpack-doc-") as tmp:
        tmp_path = Path(tmp)
        src = tmp_path / "input.doc"
        src.write_bytes(blob)
        try:
            subprocess.run(
                [
                    soffice,
                    "--headless",
                    "--nologo",
                    "--nolockcheck",
                    "--nodefault",
                    "--nofirststartwizard",
                    "--convert-to",
                    "docx",
                    "--outdir",
                    str(tmp_path),
                    str(src),
                ],
                check=True,
                capture_output=True,
                timeout=timeout_s,
            )
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError):
            return None

        out = tmp_path / "input.docx"
        if not out.is_file():
            candidates = sorted(tmp_path.glob("*.docx"))
            if not candidates:
                return None
            out = candidates[0]
        data = out.read_bytes()
        return data or None
