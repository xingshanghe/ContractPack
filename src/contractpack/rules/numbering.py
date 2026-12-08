"""Numbering pattern match + heading score (deterministic)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from contractpack.models.types import Block


@dataclass(frozen=True)
class NumberHit:
    pattern_id: str
    number: str
    level: int
    weight: float


@dataclass(frozen=True)
class HeadingScore:
    score: float
    hit: NumberHit | None
    reasons: tuple[str, ...]


def _compile_patterns(numbering: dict[str, Any]) -> list[tuple[dict[str, Any], re.Pattern[str]]]:
    out: list[tuple[dict[str, Any], re.Pattern[str]]] = []
    for pat in numbering.get("patterns") or []:
        out.append((pat, re.compile(pat["regex"])))
    return out


def match_number(text: str, numbering: dict[str, Any]) -> NumberHit | None:
    stripped = text.strip()
    for pat, cre in _compile_patterns(numbering):
        m = cre.match(stripped)
        if not m:
            continue
        number = m.group(0).strip()
        level = pat.get("level")
        if pat.get("level_from_dots"):
            # "4.2.1" → level 3
            level = number.count(".") + 1
        if level is None:
            level = 1
        return NumberHit(
            pattern_id=str(pat["id"]),
            number=number.rstrip(".、"),
            level=int(level),
            weight=float(pat.get("weight", 0.40)),
        )
    return None


def score_heading(
    block: Block,
    numbering: dict[str, Any],
    *,
    prev_level: int | None = None,
) -> HeadingScore:
    scoring = numbering.get("scoring") or {}
    short_max = int(numbering.get("short_line_max_chars", 40))
    text = (block.text or "").strip()
    score = 0.0
    reasons: list[str] = []

    hit = match_number(text, numbering)
    if hit is not None:
        score += float(scoring.get("number_hit", hit.weight))
        reasons.append(f"number:{hit.pattern_id}")

    style = block.style or {}
    if block.type == "heading" or style.get("h") is not None or "heading" in str(
        style.get("style_name", "")
    ).lower():
        score += float(scoring.get("style_heading", 0.25))
        reasons.append("style_heading")

    if style.get("bold"):
        score += float(scoring.get("font_anomaly", 0.10))
        reasons.append("bold")

    if text and len(text) <= short_max and not text.endswith(("。", ".", "；", ";")):
        score += float(scoring.get("short_line", 0.10))
        reasons.append("short_line")

    if hit is not None and prev_level is not None:
        # Prefer small level steps (same, +1, or -1..-2).
        delta = abs(hit.level - prev_level)
        if delta <= 1 or (hit.level == prev_level + 1):
            score += float(scoring.get("neighbor_consistency", 0.15))
            reasons.append("neighbor_ok")

    # Block already typed as table → never a clause heading.
    if block.type == "table":
        return HeadingScore(score=0.0, hit=None, reasons=("table",))

    return HeadingScore(score=min(score, 1.0), hit=hit, reasons=tuple(reasons))


def is_attachment_heading(text: str, numbering: dict[str, Any]) -> bool:
    cre = re.compile(numbering.get("attachment_regex") or r"^附件")
    return bool(cre.match(text.strip()))
