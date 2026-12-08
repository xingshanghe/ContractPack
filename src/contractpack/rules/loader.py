"""Load and integrity-check rule packs; resolve role overlays."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from contractpack.config import DEFAULT_DOC_ROLE, normalize_doc_role
from contractpack.errors import ReasonCode, RejectError
from contractpack.hashing import sha256_hex


class RulePackError(RejectError):
    def __init__(self, message: str) -> None:
        super().__init__(ReasonCode.RULE_PACK_INVALID, message)


@dataclass(frozen=True)
class RulePack:
    rules_ver: str
    numbering: dict[str, Any]
    slots: dict[str, dict[str, Any]] = field(default_factory=dict)
    refs: dict[str, Any] = field(default_factory=dict)
    root: Path = field(default_factory=Path)
    doc_role: str = DEFAULT_DOC_ROLE


def _rules_root() -> Path:
    return Path(__file__).resolve().parent


def rebuild_manifest(root: Path | None = None) -> dict[str, Any]:
    base = root or _rules_root()
    files: dict[str, str] = {}
    for path in sorted(base.rglob("*.json")):
        if path.name == "MANIFEST.json":
            continue
        rel = path.relative_to(base).as_posix()
        files[rel] = "sha256:" + sha256_hex(path.read_bytes())
    manifest = {"rules_ver": "rules-1.0.0", "files": files}
    (base / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return manifest


def _load_slot_files(slots_dir: Path) -> dict[str, dict[str, Any]]:
    slots: dict[str, dict[str, Any]] = {}
    if not slots_dir.is_dir():
        return slots
    for path in sorted(slots_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        slots[str(data.get("name") or path.stem)] = data
    return slots


def _copy_pack(pack: RulePack) -> RulePack:
    """Return a defensive copy so callers cannot poison the cache."""
    return RulePack(
        rules_ver=pack.rules_ver,
        numbering=json.loads(json.dumps(pack.numbering)),
        slots=json.loads(json.dumps(pack.slots)),
        refs=json.loads(json.dumps(pack.refs)),
        root=pack.root,
        doc_role=pack.doc_role,
    )


def _merge_role_overlay(base: RulePack, doc_role: str) -> RulePack:
    """Merge roles/<doc_role>/ slots (and optional numbering/refs) onto base pack."""
    if doc_role == DEFAULT_DOC_ROLE:
        return RulePack(
            rules_ver=base.rules_ver,
            numbering=dict(base.numbering),
            slots=dict(base.slots),
            refs=dict(base.refs),
            root=base.root,
            doc_role=doc_role,
        )

    overlay_root = base.root / "roles" / doc_role
    if not overlay_root.is_dir():
        raise RulePackError(f"missing rule overlay for doc_role={doc_role!r}: {overlay_root}")

    slots = dict(base.slots)
    numbering = dict(base.numbering)
    refs = dict(base.refs)
    slots.update(_load_slot_files(overlay_root / "slots"))
    numbering_path = overlay_root / "numbering.json"
    if numbering_path.is_file():
        numbering = json.loads(numbering_path.read_text(encoding="utf-8"))
    refs_path = overlay_root / "refs.json"
    if refs_path.is_file():
        refs = json.loads(refs_path.read_text(encoding="utf-8"))

    return RulePack(
        rules_ver=base.rules_ver,
        numbering=numbering,
        slots=slots,
        refs=refs,
        root=base.root,
        doc_role=doc_role,
    )


@lru_cache(maxsize=4)
def load_rule_pack(rules_ver: str | None = None) -> RulePack:
    root = _rules_root()
    manifest_path = root / "MANIFEST.json"
    if not manifest_path.is_file():
        raise RulePackError(f"missing MANIFEST.json under {root}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ver = str(manifest.get("rules_ver"))
    if rules_ver is not None and rules_ver != ver:
        raise RulePackError(f"rules_ver {rules_ver!r} not available; shipped {ver!r}")

    files = manifest.get("files") or {}
    for rel, expected in files.items():
        path = root / rel
        if not path.is_file():
            raise RulePackError(f"missing rule file: {rel}")
        actual = "sha256:" + sha256_hex(path.read_bytes())
        if actual != expected:
            raise RulePackError(f"rule file hash mismatch for {rel}: {actual} != {expected}")

    numbering = json.loads((root / "numbering.json").read_text(encoding="utf-8"))
    refs: dict[str, Any] = {}
    refs_path = root / "refs.json"
    if refs_path.is_file():
        refs = json.loads(refs_path.read_text(encoding="utf-8"))

    slots = _load_slot_files(root / "slots")

    return RulePack(
        rules_ver=ver,
        numbering=numbering,
        slots=slots,
        refs=refs,
        root=root,
        doc_role=DEFAULT_DOC_ROLE,
    )


@lru_cache(maxsize=16)
def _resolve_rules_cached(doc_role: str, rules_ver: str | None) -> RulePack:
    base = load_rule_pack(rules_ver)
    return _merge_role_overlay(base, doc_role)


def resolve_rules(doc_role: str = DEFAULT_DOC_ROLE, rules_ver: str | None = None) -> RulePack:
    """Select rule pack for a document role; overlays merge onto the base pack."""
    role = normalize_doc_role(doc_role)
    return _copy_pack(_resolve_rules_cached(role, rules_ver))
