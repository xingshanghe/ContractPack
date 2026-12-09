"""T3: repair missing / synthetic clause numbering via model (optional)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from contractpack.config import ParseSettings
from contractpack.hashing import sha256_hex
from contractpack.models.types import Clause
from contractpack.tasks.executor import TaskExecutor, UnitInput


def _needs_repair(clause: Clause) -> bool:
    if clause.source == "attachment":
        return False
    if not (clause.number or "").strip():
        return True
    if clause.key.startswith("auto."):
        return True
    return False


def _uid(key: str, text: str, page: int) -> str:
    material = f"{key}|{page}|{text}".encode()
    return "c_" + sha256_hex(material)[:8]


def _page_of(clause: Clause) -> int:
    if clause.spans:
        try:
            return int(clause.spans[0].get("page", 1))
        except (TypeError, ValueError, AttributeError):
            return 1
    return 1


def repair_clause_numbering(
    clauses: list[Clause],
    *,
    executor: TaskExecutor,
    parse: ParseSettings,
) -> tuple[list[Clause], list[str], int]:
    """Return (possibly updated clauses, warnings, t3_calls).

    Abstain / low confidence keeps the original synthetic clause untouched.
    """
    warnings: list[str] = []
    if not clauses:
        return clauses, warnings, 0

    pending_idx: list[int] = []
    units: list[UnitInput] = []
    for i, clause in enumerate(clauses):
        if not _needs_repair(clause):
            continue
        prev = clauses[i - 1] if i > 0 else None
        nxt = clauses[i + 1] if i + 1 < len(clauses) else None
        header_parts = []
        if prev:
            header_parts.append(f"prev:{prev.number or prev.key} {prev.title}".strip())
        if nxt:
            header_parts.append(f"next:{nxt.number or nxt.key} {nxt.title}".strip())
        units.append(
            UnitInput(
                unit_id=clause.key,
                ctx={
                    "text": (clause.text or "")[:800],
                    "header": " | ".join(header_parts),
                },
            )
        )
        pending_idx.append(i)

    if not units:
        return clauses, warnings, 0

    outcomes = executor.run_many("repair_numbering", units)
    t3_calls = len(units)
    # Rebuild immutably: copy list then replace accepted slots.
    out = list(clauses)
    key_remap: dict[str, str] = {}

    for idx, outcome in zip(pending_idx, outcomes, strict=True):
        clause = out[idx]
        if outcome.status != "accepted" or not outcome.output:
            warnings.append(f"repair_numbering_abstain:{clause.key}")
            continue
        conf = float(outcome.output.get("confidence") or outcome.confidence or 0.0)
        if conf < parse.orphan_confidence:
            warnings.append(f"repair_numbering_low_conf:{clause.key}")
            continue
        number = str(outcome.output.get("number") or "").strip()
        if not number:
            warnings.append(f"repair_numbering_empty:{clause.key}")
            continue
        try:
            level = int(outcome.output.get("level") or clause.level or 1)
        except (TypeError, ValueError):
            level = clause.level or 1
        level = max(1, min(level, 6))
        old_key = clause.key
        new_key = number
        # Avoid colliding with an existing non-auto key.
        if any(c.key == new_key for j, c in enumerate(out) if j != idx):
            warnings.append(f"repair_numbering_collision:{old_key}->{new_key}")
            continue
        parent_path = outcome.output.get("parent_path")
        path: list[str]
        parent: str | None = None
        if isinstance(parent_path, str) and parent_path.strip():
            parts = [p for p in parent_path.replace(">", "/").split("/") if p.strip()]
            known = {c.key for j, c in enumerate(out) if j != idx}
            # Also accept parents already remapped in this pass.
            known.update(key_remap.values())
            if parts and parts[-1] in known:
                parent = parts[-1]
                path = parts + [new_key]
            elif parts and any(p in known for p in parts):
                valid = [p for p in parts if p in known]
                parent = valid[-1]
                path = valid + [new_key]
            else:
                warnings.append(f"repair_numbering_missing_parent:{clause.key}")
                path = [new_key]
                parent = None
        else:
            path = [new_key]
        title = clause.title
        raw = (clause.text or "").strip()
        if number and raw.startswith(number):
            title = raw[len(number) :].lstrip(" \t.、:：").split("\n", 1)[0]

        updated = replace(
            clause,
            key=new_key,
            uid=_uid(new_key, clause.text, _page_of(clause)),
            number=number,
            level=level,
            title=title,
            path=path,
            parent=parent,
            confidence=conf,
            source="model",
        )
        out[idx] = updated
        if old_key != new_key:
            key_remap[old_key] = new_key

    if key_remap:
        remapped: list[Clause] = []
        for clause in out:
            children = [key_remap.get(c, c) for c in clause.children]
            parent = key_remap.get(clause.parent, clause.parent) if clause.parent else None
            path = [key_remap.get(p, p) for p in clause.path]
            if children != clause.children or parent != clause.parent or path != clause.path:
                remapped.append(replace(clause, children=children, parent=parent, path=path))
            else:
                remapped.append(clause)
        out = remapped
        # Re-link children lists on parents.
        by_key = {c.key: c for c in out}
        for clause in out:
            if clause.parent and clause.parent in by_key:
                parent_c = by_key[clause.parent]
                if clause.key not in parent_c.children:
                    by_key[clause.parent] = replace(
                        parent_c, children=[*parent_c.children, clause.key]
                    )
        out = list(by_key.values())

    return out, warnings, t3_calls
