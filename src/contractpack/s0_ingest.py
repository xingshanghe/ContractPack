"""S0: ingest — read bytes, hash, size/encrypt probe, reject codes."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from contractpack.errors import ReasonCode, RejectError
from contractpack.hashing import doc_id_from_blob, sha256_hex

# 200 MB hard cap for W1 (configurable later).
DEFAULT_MAX_BYTES = 200 * 1024 * 1024

_PDF_ENCRYPT_MARKERS = (b"/Encrypt",)


@dataclass(frozen=True)
class IngestResult:
    path: Path
    blob: bytes
    sha256: str
    doc_id: str
    size_mb: float
    magic: str
    suffix: str


def _magic_of(blob: bytes) -> str:
    if blob.startswith(b"%PDF"):
        return "%PDF"
    if blob.startswith(b"PK"):
        return "PK"
    if blob.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if blob.startswith(b"{\\rtf"):
        return "rtf"
    # OLE Compound File (legacy .doc)
    if blob.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole"
    head = blob.lstrip()[:64].lower()
    if head.startswith(b"<!doctype html") or head.startswith(b"<html"):
        return "html"
    return "unknown"


def _looks_encrypted_pdf(blob: bytes) -> bool:
    # Shallow scan of the first 256 KiB for /Encrypt dictionary marker.
    head = blob[: 256 * 1024]
    return any(m in head for m in _PDF_ENCRYPT_MARKERS)


def ingest(path: str | Path, *, max_bytes: int = DEFAULT_MAX_BYTES) -> IngestResult:
    p = Path(path)
    if not p.is_file():
        raise RejectError(ReasonCode.CORRUPT_FILE, f"not a file: {p}")

    size = p.stat().st_size
    if size == 0:
        raise RejectError(ReasonCode.EMPTY_INPUT, "empty file")
    if size > max_bytes:
        raise RejectError(
            ReasonCode.TOO_LARGE,
            f"file size {size} exceeds max_bytes={max_bytes}",
        )

    blob = p.read_bytes()
    if len(blob) == 0:
        raise RejectError(ReasonCode.EMPTY_INPUT, "empty file")
    if len(blob) > max_bytes:
        # Race: file grew after stat.
        raise RejectError(
            ReasonCode.TOO_LARGE,
            f"file size {len(blob)} exceeds max_bytes={max_bytes}",
        )

    magic = _magic_of(blob)
    if magic == "%PDF" and _looks_encrypted_pdf(blob):
        raise RejectError(ReasonCode.ENCRYPTED, "encrypted PDF rejected (decrypt not enabled)")

    digest = sha256_hex(blob)
    return IngestResult(
        path=p,
        blob=blob,
        sha256=digest,
        doc_id=doc_id_from_blob(blob),
        size_mb=round(len(blob) / (1024 * 1024), 4),
        magic=magic,
        suffix=p.suffix.lower().lstrip("."),
    )
