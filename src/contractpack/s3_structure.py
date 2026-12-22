"""S3: structure reconstruction — clause tree from blocks (rules + optional T2)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from contractpack.anchors.quote import enrich_span
from contractpack.config import ParseSettings
from contractpack.hashing import sha256_hex
from contractpack.models.types import Block, Clause, Table
from contractpack.rules.loader import RulePack
from contractpack.rules.numbering import HeadingScore, is_attachment_heading, score_heading
from contractpack.s3_orphan_salvage import salvage_orphans
from contractpack.s3_repair_numbering import repair_clause_numbering
from contractpack.tasks.executor import TaskExecutor, TaskOutcome, UnitInput


@dataclass
class StructureResult:
    clauses: list[Clause] = field(default_factory=list)
    orphan_blocks: list[Block] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    t2_calls: int = 0
    t3_calls: int = 0


def _uid(key: str, text: str, page: int) -> str:
    """Content-stable clause uid (not a random UUID)."""
    material = f"{key}|{page}|{text}".encode()
    return "c_" + sha256_hex(material)[:8]


def _fingerprint(text: str) -> str:
    return "sha256:" + sha256_hex(text.encode("utf-8"))


def _split_title(text: str, number: str) -> tuple[str, str]:
    """Return (number, title) from heading line."""
    raw = text.strip()
    if number and raw.startswith(number):
        rest = raw[len(number) :].lstrip(" \t.、:：")
        return number, rest
    # Fallback: first whitespace split.
    parts = re.split(r"\s+", raw, maxsplit=1)
    if len(parts) == 2:
        return parts[0], parts[1]
    return number or raw, ""


def _block_span(block: Block) -> dict[str, Any]:
    span: dict[str, Any] = {"page": block.page, "char": block.char_span or [0, len(block.text)]}
    if block.bbox is not None:
        span["bbox"] = list(block.bbox)
    return enrich_span(span, text=block.text or "")


def _rule_decide_heading(
    block: Block,
    score: HeadingScore,
    *,
    parse: ParseSettings,
) -> tuple[bool, int, float, str] | None:
    """Rule-only decision. None means ambiguous (may need T2)."""
    high = parse.heading_threshold
    low = parse.heading_ambiguous_low

    if score.score >= high:
        level = score.hit.level if score.hit else int((block.style or {}).get("h") or 1)
        return True, level, min(1.0, score.score), "rule"

    # Numbering + supporting cue → skip T2 even below `high`.
    reasons = set(score.reasons)
    if (
        score.hit is not None
        and score.score >= low
        and (reasons & {"style_heading", "short_line", "bold", "neighbor_ok"})
    ):
        return True, score.hit.level, min(1.0, max(score.score, high * 0.9)), "rule_number"

    # Bold short titles score ~0.20 (< ambiguous_low) but are reliable headings.
    if score.hit is None and "bold" in reasons and "short_line" in reasons:
        level = int((block.style or {}).get("h") or 1)
        return True, level, min(1.0, max(score.score, 0.40)), "rule_style"

    if score.score < low:
        return False, 0, score.score, "rule"

    return None


def _apply_model_heading(
    block: Block,
    score: HeadingScore,
    outcome: TaskOutcome,
) -> tuple[bool, int, float, str]:
    _ = block
    if outcome.status != "accepted" or not outcome.output:
        return False, 0, score.score, "model_abstain"
    is_h = bool(outcome.output.get("is_heading"))
    level = int(outcome.output.get("level") or (score.hit.level if score.hit else 1))
    conf = float(outcome.output.get("confidence") or score.score)
    return is_h, level, conf, "model"


def _parse_table_block(block: Block, index: int) -> Table:
    rows = [line.split(" | ") for line in block.text.splitlines() if line.strip()]
    cells: list[dict[str, Any]] = []
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            cell: dict[str, Any] = {"r": r, "c": c, "text": text, "rowspan": 1, "colspan": 1}
            if block.bbox is not None:
                cell["bbox"] = list(block.bbox)
            if block.char_span is not None:
                cell_span: dict[str, Any] = {"page": block.page, "char": list(block.char_span)}
                if block.bbox is not None:
                    cell_span["bbox"] = list(block.bbox)
                cell["spans"] = [enrich_span(cell_span, text=text)]
            cells.append(cell)
    return Table(
        id=f"t_{index}",
        page=block.page,
        rows=rows,
        cells=cells,
        bbox=list(block.bbox) if block.bbox else None,
        confidence=0.9,
    )


def structure_blocks(
    blocks: list[Block],
    *,
    rules: RulePack,
    parse: ParseSettings,
    executor: TaskExecutor | None = None,
) -> StructureResult:
    numbering = rules.numbering
    result = StructureResult()
    stats: dict[str, Any] = {
        "blocks": len(blocks),
        "headings": 0,
        "ambiguous": 0,
        "t2_calls": 0,
        "orphans": 0,
        "tables": 0,
    }

    # Pass 1: rule classification; collect ambiguous blocks for batched T2.
    pending: list[tuple[int, Block, HeadingScore, UnitInput]] = []
    provisional: list[tuple[Block, bool, int, float, str, HeadingScore] | None] = [None] * len(
        blocks
    )
    prev_level: int | None = None
    for i, block in enumerate(blocks):
        if block.type == "table":
            provisional[i] = (block, False, 0, 0.0, "table", HeadingScore(0.0, None, ("table",)))
            continue
        if is_attachment_heading(block.text, numbering):
            result.warnings.append(f"attachment_heading:{block.id}")
            provisional[i] = (block, True, 1, 0.9, "attachment", score_heading(block, numbering))
            prev_level = 1
            stats["headings"] += 1
            continue

        score = score_heading(block, numbering, prev_level=prev_level)
        decided = _rule_decide_heading(block, score, parse=parse)
        if decided is not None:
            is_h, level, conf, source = decided
            if is_h and score.score >= parse.heading_threshold:
                stats["rule_high_headings"] = stats.get("rule_high_headings", 0) + 1
            if is_h:
                prev_level = level
                stats["headings"] += 1
            provisional[i] = (block, is_h, level, conf, source, score)
            continue

        stats["ambiguous"] = stats.get("ambiguous", 0) + 1
        prev = blocks[i - 1] if i > 0 else None
        nxt = blocks[i + 1] if i + 1 < len(blocks) else None
        if executor is None:
            style = block.style or {}
            reasons = set(score.reasons)
            # Bold+short scores ~0.20 (< ambiguous_low); still treat as heading
            # in rules-only mode so nonstd titles aren't deferred to salvage.
            bold_short = "bold" in reasons and "short_line" in reasons
            styleish = (
                block.type == "heading"
                or style.get("h") is not None
                or "style_heading" in reasons
                or bold_short
                or (
                    score.score >= parse.heading_ambiguous_low
                    and (reasons & {"style_heading", "bold"})
                    and ("short_line" in reasons or "style_heading" in reasons)
                )
            )
            if styleish:
                level = int(style.get("h") or (score.hit.level if score.hit else 1))
                provisional[i] = (block, True, level, max(score.score, 0.40), "rule_style", score)
                prev_level = level
                stats["headings"] += 1
            else:
                provisional[i] = (block, False, 0, score.score, "rule", score)
            continue

        unit = UnitInput(
            unit_id=block.id,
            ctx={
                "text": block.text,
                "prev": (prev.text if prev else "")[:200],
                "next": (nxt.text if nxt else "")[:200],
            },
        )
        pending.append((i, block, score, unit))
        # Placeholder; filled after batch.
        provisional[i] = None

    if pending and executor is not None:
        outcomes = executor.run_many("is_heading", [p[3] for p in pending])
        # t2_calls = units that needed model (compat); t2_batches ≈ gateway round-trips.
        stats["t2_units"] = len(pending)
        stats["t2_calls"] = len(pending)
        batch_max = max(1, int(executor.registry.get("is_heading").batch_max or 1))
        uncached = sum(1 for o in outcomes if (o.calls or 0) > 0)
        stats["t2_batches"] = (uncached + batch_max - 1) // batch_max if uncached else 0
        for (i, block, score, _unit), outcome in zip(pending, outcomes, strict=True):
            is_h, level, conf, source = _apply_model_heading(block, score, outcome)
            if is_h:
                prev_level = level
                stats["headings"] += 1
            provisional[i] = (block, is_h, level, conf, source, score)

    flags: list[tuple[Block, bool, int, float, str, HeadingScore]] = []
    for slot in provisional:
        assert slot is not None
        flags.append(slot)

    # Build clauses: heading + following body until next heading.
    stack: list[Clause] = []  # ancestry by level
    clause_index = 0
    table_index = 0
    i = 0
    while i < len(flags):
        block, is_h, level, conf, source, score = flags[i]

        if block.type == "table":
            table_index += 1
            result.tables.append(_parse_table_block(block, table_index))
            stats["tables"] += 1
            i += 1
            continue

        if not is_h:
            # Body before any clause → orphan.
            result.orphan_blocks.append(block)
            stats["orphans"] += 1
            i += 1
            continue

        if conf < parse.orphan_confidence and source in {"model", "model_abstain"}:
            result.orphan_blocks.append(block)
            stats["orphans"] += 1
            result.warnings.append(f"low_confidence_heading:{block.id}")
            i += 1
            continue

        number = score.hit.number if score.hit else ""
        number, title = _split_title(block.text, number)
        body_parts = [block.text]
        spans = [_block_span(block)]
        j = i + 1
        while j < len(flags):
            b2, is_h2, *_rest = flags[j]
            if is_h2 or b2.type == "table":
                break
            body_parts.append(b2.text)
            spans.append(_block_span(b2))
            j += 1

        text = "\n".join(body_parts)
        truncated = False
        if len(text) > parse.max_clause_chars:
            text = text[: parse.max_clause_chars]
            truncated = True
            result.warnings.append(f"clause_truncated:{block.id}")

        # Derive key: prefer number, else synthetic.
        clause_index += 1
        key = number if number else f"auto.{clause_index}"

        # Parent from stack: last clause with smaller level.
        while stack and stack[-1].level >= level:
            stack.pop()
        parent_key = stack[-1].key if stack else None
        if parent_key:
            stack[-1].children.append(key)

        path = [c.key for c in stack] + [key]
        clause = Clause(
            key=key,
            uid=_uid(key, text, block.page),
            text=text,
            spans=spans,
            path=path,
            level=level,
            number=number,
            title=title,
            normalized=text,
            type="attachment" if source == "attachment" else "other",
            parent=parent_key,
            children=[],
            confidence=conf,
            source=source,
            fingerprint=_fingerprint(text),
        )
        if truncated:
            clause.norm_ops.append({"op": "truncate", "lossless": False})
        result.clauses.append(clause)
        if source != "attachment":
            stack.append(clause)
        i = j

    stats["orphans_raw"] = int(stats.get("orphans", 0))
    stats["orphans_salvaged"] = 0

    if result.orphan_blocks and getattr(parse, "orphan_salvage", True):
        salvaged = salvage_orphans(
            result.orphan_blocks,
            existing_clauses=result.clauses,
            numbering=numbering,
            parse=parse,
        )
        if salvaged.clauses or salvaged.remaining_blocks != result.orphan_blocks:
            result.clauses.extend(salvaged.clauses)
            result.warnings.extend(salvaged.warnings)
            stats["orphans_salvaged"] = int(salvaged.stats.get("orphans_salvaged", 0))
            stats["salvage_clauses"] = len(salvaged.clauses)
            # Keep only blocks that were not consumed into synthetic clauses.
            result.orphan_blocks = list(salvaged.remaining_blocks)
            stats["orphans"] = len(result.orphan_blocks)
            # Avoid pointless model escalation once salvage produced structure.
            if salvaged.clauses and int(stats.get("headings", 0)) == 0:
                stats["headings"] = len(salvaged.clauses)

    if executor is not None and result.clauses:
        repaired, repair_warnings, t3_calls = repair_clause_numbering(
            result.clauses,
            executor=executor,
            parse=parse,
        )
        result.clauses = repaired
        result.warnings.extend(repair_warnings)
        stats["t3_calls"] = t3_calls
        result.t3_calls = t3_calls

    stats["clauses"] = len(result.clauses)
    result.stats = stats
    result.t2_calls = int(stats.get("t2_calls", 0))
    return result
