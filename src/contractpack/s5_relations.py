"""S5: relation extraction — refs / defs / precedence (structural only)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from contractpack.models.types import Clause, Edge
from contractpack.rules.loader import RulePack
from contractpack.tasks.executor import TaskExecutor

_CN_NUM = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}


@dataclass
class RelationResult:
    edges: list[Edge] = field(default_factory=list)
    unresolved_refs: int = 0
    warnings: list[str] = field(default_factory=list)
    t5_calls: int = 0


def _cn_article_to_key(token: str) -> str:
    """Map 三 / 3 → best-effort number token used in keys."""
    if token.isdigit():
        return token
    # Simple 1–99
    if token in _CN_NUM and _CN_NUM[token] < 10:
        return str(_CN_NUM[token])
    if token == "十":
        return "10"
    if token.startswith("十"):
        return str(10 + _CN_NUM.get(token[1:], 0))
    if "十" in token:
        a, _, b = token.partition("十")
        return str(_CN_NUM.get(a, 1) * 10 + (_CN_NUM.get(b, 0) if b else 0))
    return token


def _candidates_for_ref(token: str, clauses: list[Clause]) -> list[Clause]:
    """Deterministic candidate retrieval (no model)."""
    keys = {c.key: c for c in clauses}
    # Exact key match variants.
    variants = {
        token,
        f"第{token}条",
        token if token.startswith("第") else f"第{token}条",
    }
    # Numeric forms from Chinese.
    num = _cn_article_to_key(token)
    variants.add(num)
    variants.add(f"第{num}条")

    hits = [keys[k] for k in variants if k in keys]
    if hits:
        return hits

    # Prefix / contains on number or key.
    soft: list[Clause] = []
    for c in clauses:
        if token and (token in c.key or token in c.number or num == c.number) or c.number and (c.number == num or c.number.endswith(num)):
            soft.append(c)
    return soft[:10]


def relate(
    clauses: list[Clause],
    *,
    rules: RulePack,
    executor: TaskExecutor | None = None,
) -> RelationResult:
    _ = executor  # T5/T6 reserved for multi-candidate in later polish
    result = RelationResult()
    patterns = []
    for pat in rules.refs.get("patterns") or []:
        patterns.append((pat, re.compile(pat["regex"])))

    for clause in clauses:
        for pat, cre in patterns:
            for match in cre.finditer(clause.text):
                raw = match.group(0)
                etype = str(pat.get("type") or "ref")
                if etype == "def":
                    result.edges.append(
                        Edge(
                            from_=clause.key,
                            to=None,
                            type="def",
                            text=raw,
                            confidence=0.95,
                            resolved_to=None,
                        )
                    )
                    continue
                if etype == "precedence":
                    result.edges.append(
                        Edge(
                            from_=clause.key,
                            to=clause.key,
                            type="precedence",
                            text=raw,
                            confidence=0.95,
                            resolved_to=clause.key,
                        )
                    )
                    continue

                # ref
                token = match.group(1) if match.lastindex else raw
                if raw in {"上述", "该条", "本条"}:
                    # Anaphora: resolve to previous clause if any.
                    idx = next((i for i, c in enumerate(clauses) if c.key == clause.key), -1)
                    target = clauses[idx - 1].key if idx > 0 else None
                    if target:
                        result.edges.append(
                            Edge(
                                from_=clause.key,
                                to=target,
                                type="ref",
                                text=raw,
                                confidence=0.9,
                                resolved_to=target,
                            )
                        )
                    else:
                        result.unresolved_refs += 1
                        result.edges.append(
                            Edge(
                                from_=clause.key,
                                to=None,
                                type="ref",
                                text=raw,
                                confidence=0.4,
                                resolved_to=None,
                            )
                        )
                    continue

                cands = _candidates_for_ref(token, clauses)
                # Don't self-link when the heading itself matches "第X条".
                cands = [c for c in cands if c.key != clause.key]
                if len(cands) == 1:
                    target = cands[0].key
                    result.edges.append(
                        Edge(
                            from_=clause.key,
                            to=target,
                            type="ref",
                            text=raw,
                            confidence=0.95,
                            resolved_to=target,
                        )
                    )
                elif len(cands) == 0:
                    result.unresolved_refs += 1
                    result.edges.append(
                        Edge(
                            from_=clause.key,
                            to=None,
                            type="ref",
                            text=raw,
                            confidence=0.3,
                            resolved_to=None,
                        )
                    )
                else:
                    # Multi-candidate: leave unresolved in rules-only mode (T5 later).
                    result.unresolved_refs += 1
                    result.warnings.append(f"ambiguous_ref:{clause.key}:{raw}")
                    result.edges.append(
                        Edge(
                            from_=clause.key,
                            to=None,
                            type="ref",
                            text=raw,
                            confidence=0.5,
                            resolved_to=None,
                        )
                    )
    return result
