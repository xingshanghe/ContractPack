"""S4: rule-first slot extraction with norm_ops."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from contractpack.anchors.quote import enrich_span
from contractpack.config import ParseSettings
from contractpack.hashing import sha256_hex
from contractpack.models.types import Block, Clause, Slot
from contractpack.rules.loader import RulePack
from contractpack.tasks.executor import TaskExecutor

_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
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
class ExtractResult:
    slots: list[Slot] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    t4_calls: int = 0


def _slot_id(clause_key: str, name: str, value: str, start: int) -> str:
    material = f"{clause_key}|{name}|{start}|{value}".encode()
    return "s_" + sha256_hex(material)[:10]


def _cn_num_to_int(text: str) -> int | None:
    if text.isdigit():
        return int(text)
    if text in _CN_DIGITS and _CN_DIGITS[text] < 10:
        return _CN_DIGITS[text]
    if text == "十":
        return 10
    if text.startswith("十"):
        rest = _CN_DIGITS.get(text[1:], 0)
        return 10 + rest
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return None


def _normalize_ratio(raw: str, pattern_id: str) -> tuple[Any, list[dict[str, Any]]]:
    ops: list[dict[str, Any]] = []
    if pattern_id == "percent":
        m = re.search(r"([0-9]+(?:\.[0-9]+)?)", raw)
        if not m:
            return None, ops
        before = m.group(1)
        value = float(before) / 100.0
        ops.append(
            {"op": "percent_to_ratio", "lossless": False, "before": before + "%", "after": value}
        )
        return {"ratio": value}, ops
    if pattern_id == "chinese_percent":
        m = re.search(r"百分之(.+)", raw)
        if not m:
            return None, ops
        n = _cn_num_to_int(m.group(1))
        if n is None:
            return None, ops
        value = n / 100.0
        ops.append(
            {
                "op": "cn_percent_to_ratio",
                "lossless": False,
                "before": raw,
                "after": value,
            }
        )
        return {"ratio": value}, ops
    return None, ops


def _normalize_amount(raw: str, match: re.Match[str], pattern_id: str) -> tuple[Any, list[dict[str, Any]]]:
    ops: list[dict[str, Any]] = []
    if pattern_id in {"cny_arabic", "cny_wan"}:
        num = match.group(1).replace(",", "")
        unit = match.group(2) or ""
        value = float(num)
        if unit == "万":
            value *= 10000
            ops.append({"op": "unit_wan", "lossless": False, "before": num + "万", "after": value})
        elif unit == "亿":
            value *= 100000000
            ops.append({"op": "unit_yi", "lossless": False, "before": num + "亿", "after": value})
        else:
            ops.append({"op": "parse_float", "lossless": False, "before": num, "after": value})
        return {"amount": value, "currency": "CNY"}, ops
    if pattern_id == "cny_upper":
        ops.append({"op": "upper_amount_keep_raw", "lossless": True, "before": raw, "after": raw})
        return {"amount_upper": match.group(1), "currency": "CNY"}, ops
    return None, ops


def _normalize_date(raw: str, match: re.Match[str], pattern_id: str) -> tuple[Any, list[dict[str, Any]]]:
    ops: list[dict[str, Any]] = []
    if pattern_id == "ymd":
        y, m, d = match.group(1), match.group(2), match.group(3)
        iso = f"{int(y):04d}-{int(m):02d}-{int(d):02d}"
        ops.append({"op": "to_iso_date", "lossless": False, "before": raw, "after": iso})
        return {"date": iso}, ops
    if pattern_id == "relative_days":
        anchor = match.group(1)
        n_raw = match.group(2)
        unit = match.group(4)
        n = _cn_num_to_int(n_raw) if not n_raw.isdigit() else int(n_raw)
        ops.append(
            {
                "op": "relative_date_expr",
                "lossless": True,
                "before": raw,
                "after": f"{anchor}+{n}{unit}",
            }
        )
        return {"relative": {"anchor": anchor, "n": n, "unit": unit}}, ops
    return None, ops


def _clause_char_base(clause: Clause) -> tuple[int, int]:
    if clause.spans:
        return int(clause.spans[0]["page"]), int(clause.spans[0]["char"][0])
    return 1, 0


def _block_char_base(block: Block) -> tuple[int, int]:
    if block.char_span and len(block.char_span) >= 2:
        return int(block.page), int(block.char_span[0])
    return int(block.page), 0


def _match_value(match: re.Match[str], pat: dict[str, Any]) -> tuple[str, int, int]:
    """Return (value, start, end) preferring pattern group_value when set."""
    group = pat.get("group_value")
    if group is not None:
        try:
            g = int(group)
            if match.lastindex and g <= match.lastindex and match.group(g) is not None:
                return match.group(g), match.start(g), match.end(g)
        except (TypeError, ValueError, IndexError):
            pass
    return match.group(0), match.start(), match.end()


def _slot_out_name(slot_name: str, pat: dict[str, Any]) -> str:
    if pat.get("out_name"):
        return str(pat["out_name"])
    if slot_name == "ratio":
        return "payment.ratio"
    if slot_name == "header":
        return str(pat.get("id") or "header")
    return slot_name


def _normalize_party(match: re.Match[str], value: str, pattern_id: str) -> tuple[Any, list[dict[str, Any]]]:
    ops = [{"op": "identity", "lossless": True, "before": value, "after": value}]
    if pattern_id == "uscc":
        return {"uscc": value}, ops
    role = None
    if match.lastindex and match.lastindex >= 1:
        role = match.group(1)
    return {"role": role, "name": value}, ops


def _normalize_header(out_name: str, value: str) -> tuple[Any, list[dict[str, Any]]]:
    text = value.strip()
    ops = [{"op": "strip", "lossless": True, "before": value, "after": text}]
    return {"text": text, "field": out_name}, ops


def _extract_from_text(
    *,
    text: str,
    clause_key: str,
    page: int,
    base: int,
    rules: RulePack,
    parse: ParseSettings,
    result: ExtractResult,
    slot_filter: set[str] | None = None,
    from_block: bool = False,
) -> None:
    for slot_name, spec in rules.slots.items():
        if slot_filter is not None and slot_name not in slot_filter:
            continue
        for pat in spec.get("patterns") or []:
            if pat.get("blocks_only") and not from_block:
                continue
            cre = re.compile(pat["regex"])
            for match in cre.finditer(text):
                value, start, end = _match_value(match, pat)
                value = value.strip()
                if not value:
                    continue
                full = match.group(0)
                pid = str(pat["id"])
                out_name = _slot_out_name(slot_name, pat)
                normalized: Any = None
                ops: list[dict[str, Any]] = []

                if slot_name == "ratio":
                    normalized, ops = _normalize_ratio(full, pid)
                elif slot_name == "amount":
                    normalized, ops = _normalize_amount(full, match, pid)
                elif slot_name == "date":
                    normalized, ops = _normalize_date(full, match, pid)
                elif slot_name == "party":
                    normalized, ops = _normalize_party(match, value, pid)
                elif slot_name == "header":
                    normalized, ops = _normalize_header(out_name, value)
                else:
                    normalized = {"text": value}
                    ops = [{"op": "identity", "lossless": True, "before": value, "after": value}]

                conf = 1.0 if pid != "cny_upper" else 0.95
                conf = max(conf, parse.slot_fuzzy)
                result.slots.append(
                    Slot(
                        id=_slot_id(clause_key, out_name, value, start),
                        clause=clause_key,
                        name=out_name,
                        value=value,
                        normalized=normalized,
                        norm_ops=ops,
                        span=enrich_span(
                            {"page": page, "char": [base + start, base + end]},
                            text=text,
                            start=start,
                            end=end,
                        ),
                        confidence=conf,
                        source="rule",
                    )
                )


def extract_slots(
    clauses: list[Clause],
    *,
    rules: RulePack,
    parse: ParseSettings,
    executor: TaskExecutor | None = None,
    blocks: list[Block] | None = None,
) -> ExtractResult:
    _ = executor  # T4 reserved; E2 is rules-only
    result = ExtractResult()

    # Header/party fields often live in preamble blocks before clause tree.
    if blocks:
        for block in blocks:
            page, base = _block_char_base(block)
            _extract_from_text(
                text=block.text or "",
                clause_key=f"block:{block.id}",
                page=page,
                base=base,
                rules=rules,
                parse=parse,
                result=result,
                slot_filter={"header", "party", "date"},
                from_block=True,
            )

    for clause in clauses:
        page, base = _clause_char_base(clause)
        _extract_from_text(
            text=clause.text,
            clause_key=clause.key,
            page=page,
            base=base,
            rules=rules,
            parse=parse,
            result=result,
            slot_filter=None,
            from_block=False,
        )

    # Deduplicate: identical id, then same (name, value) keeping first (label patterns first).
    seen_ids: set[str] = set()
    seen_nv: set[tuple[str, str]] = set()
    unique: list[Slot] = []
    for slot in result.slots:
        if slot.id in seen_ids:
            continue
        nv = (slot.name, (slot.value or "").strip().casefold())
        if nv in seen_nv:
            continue
        seen_ids.add(slot.id)
        seen_nv.add(nv)
        unique.append(slot)
    result.slots = unique
    return result
