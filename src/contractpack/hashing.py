"""Canonical JSON (JCS-style) and content-addressable IDs."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

# Crockford base32 alphabet (lowercase), no I/L/O/U.
_CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"

# Identity of a *run* must not affect content-addressed package_id.
_VOLATILE_RUN_KEYS = frozenset({"started_at", "finished_at", "run_id", "replay_of"})


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_bytes(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def _b32_crockford(data: bytes, length: int = 26) -> str:
    """Encode digest bytes as Crockford base32 (truncated)."""
    # Convert to int then emit fixed-length alphabet digits.
    n = int.from_bytes(data, "big")
    out: list[str] = []
    for _ in range(length):
        out.append(_CROCKFORD[n & 31])
        n >>= 5
    return "".join(reversed(out))


def doc_id_from_blob(blob: bytes) -> str:
    return "doc_" + _b32_crockford(sha256_bytes(blob))


def package_id_from_hash(package_hash: str) -> str:
    digest = bytes.fromhex(package_hash) if re.fullmatch(r"[0-9a-f]{64}", package_hash) else sha256_bytes(
        package_hash.encode("utf-8")
    )
    return "pkg_" + _b32_crockford(digest)


def page_id(
    blob: bytes,
    page_no: int,
    parser_ver: str,
    ocr_ver: str = "none",
) -> str:
    material = b"|".join(
        [
            blob,
            str(page_no).encode("utf-8"),
            parser_ver.encode("utf-8"),
            ocr_ver.encode("utf-8"),
        ]
    )
    return sha256_hex(material)


def cache_key(
    *,
    doc_id: str,
    parser: str,
    ocr_model: str,
    rules: str,
    structure: str,
    prompt: str,
    schema: str,
) -> str:
    payload = {
        "doc_id": doc_id,
        "parser": parser,
        "ocr_model": ocr_model,
        "rules": rules,
        "structure": structure,
        "prompt": prompt,
        "schema": schema,
    }
    return sha256_hex(canonical_dumps(payload).encode("utf-8"))


def stage_cache_key(
    *,
    stage: str,
    doc_id: str,
    parser: str,
    ocr: str,
    rules: str,
    structure: str,
    schema: str,
) -> str:
    payload = {
        "stage": stage,
        "doc_id": doc_id,
        "parser": parser,
        "ocr": ocr,
        "rules": rules,
        "structure": structure,
        "schema": schema,
    }
    return sha256_hex(canonical_dumps(payload).encode("utf-8"))


def model_cache_key(
    *,
    task_id: str,
    task_ver: str,
    unit_hash: str,
    schema_ver: str,
    prompt_hash: str,
    alias: str,
    model_ver: str,
    temperature: float,
    seed: int,
    grammar: str,
) -> str:
    payload = {
        "task_id": task_id,
        "task_ver": task_ver,
        "unit_hash": unit_hash,
        "schema_ver": schema_ver,
        "prompt_hash": prompt_hash,
        "alias": alias,
        "model_ver": model_ver,
        "temperature": temperature,
        "seed": seed,
        "grammar": grammar,
    }
    return sha256_hex(canonical_dumps(payload).encode("utf-8"))


def strip_volatile(package: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy without wall-clock / transport-only fields."""
    out = _deep_copy_sorted(package)
    run = out.get("run")
    if isinstance(run, dict):
        for key in list(run.keys()):
            if key in _VOLATILE_RUN_KEYS:
                del run[key]
    out.pop("_links", None)
    return out


def package_hash(package: dict[str, Any]) -> str:
    stable = strip_volatile(package)
    # Exclude self-referential identity fields if present.
    stable.pop("package_hash", None)
    stable.pop("package_id", None)
    return sha256_hex(canonical_dumps(stable).encode("utf-8"))


def canonical_dumps(obj: Any) -> str:
    """JCS-inspired canonical JSON string (UTF-8 logical form)."""
    return _canonicalize(obj)


def _canonicalize(obj: Any) -> str:
    if obj is None:
        return "null"
    if obj is True:
        return "true"
    if obj is False:
        return "false"
    if isinstance(obj, str):
        return _encode_string(obj)
    if isinstance(obj, int) and not isinstance(obj, bool):
        return str(obj)
    if isinstance(obj, float):
        return _encode_number(obj)
    if isinstance(obj, list):
        return "[" + ",".join(_canonicalize(x) for x in obj) + "]"
    if isinstance(obj, dict):
        items = sorted(obj.items(), key=lambda kv: kv[0])
        return "{" + ",".join(_encode_string(k) + ":" + _canonicalize(v) for k, v in items) + "}"
    raise TypeError(f"unsupported type for canonical JSON: {type(obj)!r}")


def _encode_string(s: str) -> str:
    # Minimal JSON string encoding sufficient for our payloads.
    escaped = (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\b", "\\b")
        .replace("\f", "\\f")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _encode_number(n: float) -> str:
    if math.isnan(n):
        raise ValueError("NaN is not allowed in canonical JSON")
    if math.isinf(n):
        raise ValueError("Infinity is not allowed in canonical JSON")
    # Prefer integer form when exact.
    if n.is_integer() and abs(n) < 2**53:
        return str(int(n))
    # Use shortest round-trip repr without trailing zeros where possible.
    text = format(n, ".15g")
    return text


def _deep_copy_sorted(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _deep_copy_sorted(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_deep_copy_sorted(x) for x in obj]
    return obj
