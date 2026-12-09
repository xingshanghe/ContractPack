"""Shared run-directory layout helpers for observe UI and agent tools."""

from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

# Keep unicode letters/digits (incl. CJK); strip path-hostile / punctuation noise.
_SAFE_STEM_RE = re.compile(r"[^\w.\-]+", re.UNICODE)
_SAFE_STEM_COLLAPSE_RE = re.compile(r"_+")


def safe_stem(filename: str) -> str:
    stem = Path(filename).stem.strip() or "upload"
    cleaned = unicodedata.normalize("NFC", stem)
    cleaned = _SAFE_STEM_RE.sub("_", cleaned)
    cleaned = _SAFE_STEM_COLLAPSE_RE.sub("_", cleaned).strip("._") or "upload"
    return cleaned[:120]


def make_run_out_rel(filename: str, job_id: str, *, when: datetime | None = None) -> str:
    """Fixed layout under the project output root: ``YYYY-MM-DD/<filename>/<task_id>``."""
    stamp = (when or datetime.now(timezone.utc).astimezone()).strftime("%Y-%m-%d")
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "", (job_id or "").strip())[:32] or uuid.uuid4().hex[:12]
    return f"{stamp}/{safe_stem(filename)}/{safe_id}"
