"""S6: build budgeted units with explicit closure integrity."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from contractpack.clause_flags import is_title_only_parent
from contractpack.hashing import sha256_hex
from contractpack.models.types import Clause, Edge, Unit


@dataclass
class UnitsResult:
    units: list[Unit] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _tokens(text: str, chars_per_token: float) -> int:
    if chars_per_token <= 0:
        chars_per_token = 1.6
    return max(1, math.ceil(len(text) / chars_per_token))


def _unit_id(clause_key: str, budget: int) -> str:
    return "u_" + sha256_hex(f"{clause_key}|{budget}".encode())[:10]


def _header_for(clause: Clause, by_key: dict[str, Clause]) -> str:
    parts: list[str] = []
    if clause.path:
        parts.append(" / ".join(clause.path))
    elif clause.number or clause.title:
        parts.append(" ".join(x for x in [clause.number, clause.title] if x))
    parent = by_key.get(clause.parent or "")
    if parent:
        parts.append(f"前条：{parent.number or parent.key} {parent.title}".strip())
    return " / ".join(parts) if parts else (clause.key)


def _ref_targets(clause_key: str, edges: list[Edge]) -> list[str]:
    out: list[str] = []
    for e in edges:
        if e.from_ != clause_key or e.type != "ref":
            continue
        target = e.resolved_to or e.to
        if target and target not in out:
            out.append(target)
    return out


def _def_hits(clause: Clause, edges: list[Edge]) -> list[str]:
    hits = []
    for e in edges:
        if e.from_ == clause.key and e.type == "def":
            hits.append(e.text)
    return hits


def build_units(
    clauses: list[Clause],
    edges: list[Edge],
    *,
    budget: int = 2400,
    chars_per_token: float = 1.6,
) -> UnitsResult:
    """One unit per non–title-only clause: header + body + reference closure.

    Structural title-only parents (heading with children, no body) stay in the
    clause tree but are omitted here; child units still carry path headers.
    """
    result = UnitsResult()
    by_key = {c.key: c for c in clauses}

    for clause in clauses:
        # Structural title-only parents stay in the clause tree but are not
        # useful as standalone retrieval units; children carry path headers.
        if is_title_only_parent(clause):
            continue

        header = _header_for(clause, by_key)
        defs = _def_hits(clause, edges)
        if defs:
            header = header + " | 定义：" + "；".join(defs[:3])

        body_tokens = _tokens(clause.text, chars_per_token)
        header_tokens = _tokens(header, chars_per_token)
        used = body_tokens + header_tokens
        # Synthetic orphan salvage is always degraded so downstream can tell.
        degrade = 1 if clause.source == "orphan_salvage" else 0
        truncated_at: str | None = None

        # If body alone exceeds budget, truncate conceptually and degrade.
        if used > budget:
            degrade = max(degrade, 1)
            used = budget
            truncated_at = clause.key
            result.warnings.append(f"unit_body_over_budget:{clause.key}")

        closure: list[str] = []
        dropped: list[str] = []
        refs = _ref_targets(clause.key, edges)

        # Unresolved refs (mentioned but no target) → open unless none.
        unresolved = [
            e.text
            for e in edges
            if e.from_ == clause.key and e.type == "ref" and e.resolved_to is None and e.to is None
        ]

        for ref_key in refs:
            target = by_key.get(ref_key)
            if target is None:
                dropped.append(ref_key)
                continue
            need = _tokens(target.text, chars_per_token)
            if used + need <= budget:
                closure.append(ref_key)
                used += need
            else:
                dropped.append(ref_key)
                if truncated_at is None:
                    truncated_at = ref_key
                degrade = max(degrade, 1)

        if unresolved:
            # Keep explicit dropped markers for unresolved textual refs.
            for u in unresolved:
                marker = f"unresolved:{u}"
                if marker not in dropped:
                    dropped.append(marker)

        if dropped or unresolved:
            if closure and (dropped or unresolved):
                status: str = "partial"
            elif not closure and (dropped or unresolved):
                status = "open"
            else:
                status = "partial"
        else:
            status = "closed"

        self_contained = status == "closed"

        result.units.append(
            Unit(
                id=_unit_id(clause.key, budget),
                clauses=[clause.key],
                tokens=used,
                budget=budget,
                header=header,
                closure=closure,
                closure_status=status,  # type: ignore[arg-type]
                dropped_refs=dropped,
                truncated_at=truncated_at,
                self_contained=self_contained,
                degrade=degrade,
            )
        )

    return result


def assert_no_silent_drop(units: list[Unit]) -> list[str]:
    """Return issues if a unit claims closed/self_contained while dropping refs."""
    issues: list[str] = []
    for u in units:
        if u.closure_status == "closed" and u.dropped_refs:
            issues.append(f"{u.id}:closed_with_drops")
        if u.self_contained and u.closure_status != "closed":
            issues.append(f"{u.id}:self_contained_not_closed")
        if u.tokens > u.budget:
            issues.append(f"{u.id}:over_budget")
    return issues
