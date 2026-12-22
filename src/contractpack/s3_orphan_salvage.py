"""Salvage orphan blocks into synthetic clauses for weak-structure contracts.

Structure-first: group by soft headings / paragraph boundaries.
Never blind-chunk by fixed character windows.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from contractpack.config import ParseSettings
from contractpack.hashing import sha256_hex
from contractpack.anchors.quote import enrich_span
from contractpack.models.types import Block, Clause
from contractpack.rules.numbering import match_number, score_heading

SALVAGE_SOURCE = "orphan_salvage"
SALVAGE_CONFIDENCE = 0.45


@dataclass
class SalvageResult:
    clauses: list[Clause] = field(default_factory=list)
    remaining_blocks: list[Block] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


def _uid(key: str, text: str, page: int) -> str:
    material = f"{key}|{page}|{text}".encode()
    return "c_" + sha256_hex(material)[:8]


def _fingerprint(text: str) -> str:
    return "sha256:" + sha256_hex(text.encode("utf-8"))


def _block_span(block: Block) -> dict[str, Any]:
    span: dict[str, Any] = {"page": block.page, "char": block.char_span or [0, len(block.text)]}
    if block.bbox is not None:
        span["bbox"] = list(block.bbox)
    return enrich_span(span, text=block.text or "")


def _strong_soft_heading(block: Block, numbering: dict[str, Any]) -> bool:
    """Style / numbering cues that are safe group boundaries alone."""
    text = (block.text or "").strip()
    if not text:
        return False
    style = block.style or {}
    if block.type == "heading" or style.get("h") is not None:
        return True
    if "heading" in str(style.get("style_name", "")).lower():
        return True
    short_max = int(numbering.get("short_line_max_chars", 40))
    if style.get("bold") and len(text) <= short_max:
        return True
    score = score_heading(block, numbering)
    if score.hit is not None and score.score >= 0.40:
        return True
    return False


def _is_soft_heading(
    block: Block,
    numbering: dict[str, Any],
    *,
    next_block: Block | None = None,
) -> bool:
    """Heuristic heading without requiring full S3 heading score."""
    if _strong_soft_heading(block, numbering):
        return True
    text = (block.text or "").strip()
    if not text:
        return False
    short_max = int(numbering.get("short_line_max_chars", 40))
    if len(text) > short_max:
        return False
    if text.endswith(("。", ".", "；", ";", "！", "!")):
        return False
    # Title-like terminator, or short line followed by a longer body line.
    if text.endswith((":", "：")):
        return True
    if next_block is None:
        return False
    nxt = (next_block.text or "").strip()
    if len(nxt) > len(text) and not _strong_soft_heading(next_block, numbering):
        return True
    return False


def _next_auto_index(existing_keys: set[str], start: int = 1) -> int:
    best = start - 1
    for key in existing_keys:
        if key.startswith("auto."):
            try:
                best = max(best, int(key.split(".", 1)[1]))
            except ValueError:
                continue
    return best + 1


def salvage_orphans(
    orphan_blocks: list[Block],
    *,
    existing_clauses: list[Clause],
    numbering: dict[str, Any],
    parse: ParseSettings,
) -> SalvageResult:
    """Turn orphan block sequences into synthetic ``auto.*`` clauses."""
    result = SalvageResult()
    orphans_raw = len(orphan_blocks)
    result.stats = {"orphans_raw": orphans_raw, "orphans_salvaged": 0, "salvage_clauses": 0}

    if not getattr(parse, "orphan_salvage", True):
        result.remaining_blocks = list(orphan_blocks)
        return result
    if not orphan_blocks:
        return result

    min_chars = int(getattr(parse, "orphan_salvage_min_chars", 20))
    usable = [b for b in orphan_blocks if (b.text or "").strip()]
    if not usable:
        result.remaining_blocks = list(orphan_blocks)
        return result

    groups: list[list[Block]] = []
    current: list[Block] = []
    for i, block in enumerate(usable):
        nxt = usable[i + 1] if i + 1 < len(usable) else None
        if _is_soft_heading(block, numbering, next_block=nxt) and current:
            groups.append(current)
            current = [block]
        elif _is_soft_heading(block, numbering, next_block=nxt) and not current:
            current = [block]
        else:
            current.append(block)
    if current:
        groups.append(current)

    used_keys = {c.key for c in existing_clauses}
    auto_i = _next_auto_index(used_keys)
    salvaged_blocks = 0
    consumed_ids: set[str] = set()

    for group in groups:
        body_parts = [(b.text or "").strip() for b in group if (b.text or "").strip()]
        text = "\n".join(body_parts)
        if len(text) < min_chars:
            continue

        truncated = False
        if len(text) > parse.max_clause_chars:
            text = text[: parse.max_clause_chars]
            truncated = True
            result.warnings.append(f"clause_truncated:{group[0].id}")

        head = group[0]
        number = ""
        title = ""
        level = 1
        hit = match_number(head.text or "", numbering)
        if hit is not None:
            number = hit.number
            level = hit.level
            raw = (head.text or "").strip()
            if number and raw.startswith(number):
                title = raw[len(number) :].lstrip(" \t.、:：")
            else:
                title = raw
        elif _is_soft_heading(head, numbering, next_block=group[1] if len(group) > 1 else None) and len(
            group
        ) > 1:
            title = (head.text or "").strip()
            body_only = "\n".join(
                (b.text or "").strip() for b in group[1:] if (b.text or "").strip()
            )
            if body_only:
                text = f"{title}\n{body_only}" if not truncated else text

        if number and number not in used_keys:
            key = number
        else:
            if number and number in used_keys:
                result.warnings.append(f"salvage_key_collision:{number}")
            key = f"auto.{auto_i}"
            auto_i += 1
            # Keep detected number as metadata even when key falls back.
            if not number:
                number = ""

        used_keys.add(key)
        spans = [_block_span(b) for b in group]
        clause = Clause(
            key=key,
            uid=_uid(key, text, head.page),
            text=text,
            spans=spans,
            path=[key],
            level=level,
            number=number,
            title=title,
            normalized=text,
            type="other",
            parent=None,
            children=[],
            confidence=SALVAGE_CONFIDENCE,
            source=SALVAGE_SOURCE,
            fingerprint=_fingerprint(text),
        )
        if truncated:
            clause.norm_ops.append({"op": "truncate", "lossless": False})
        result.clauses.append(clause)
        salvaged_blocks += len(group)
        for b in group:
            consumed_ids.add(b.id)

    result.remaining_blocks = [b for b in orphan_blocks if b.id not in consumed_ids]
    result.stats["orphans_salvaged"] = salvaged_blocks
    result.stats["salvage_clauses"] = len(result.clauses)
    if result.clauses:
        result.warnings.append(f"orphan_salvaged:{len(result.clauses)}")
    if result.remaining_blocks:
        result.warnings.append(f"orphan_unsalvaged:{len(result.remaining_blocks)}")
    return result
