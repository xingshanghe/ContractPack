"""Map clause-text offsets onto package char spans."""

from __future__ import annotations

from typing import Any


def clause_spans(clause: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(clause, dict):
        return []
    return [span for span in (clause.get("spans") or []) if isinstance(span, dict)]


def clause_package_base(clause: dict[str, Any] | None) -> int | None:
    for span in clause_spans(clause):
        char = span.get("char")
        if isinstance(char, list) and len(char) == 2:
            return int(char[0])
    return None


def clause_package_range(clause: dict[str, Any] | None) -> list[int] | None:
    starts: list[int] = []
    ends: list[int] = []
    for span in clause_spans(clause):
        char = span.get("char")
        if isinstance(char, list) and len(char) == 2:
            starts.append(int(char[0]))
            ends.append(int(char[1]))
    if not starts:
        return None
    return [min(starts), max(ends)]


def package_char_for_clause_pos(
    clause: dict[str, Any] | None, pos: int, length: int
) -> list[int] | None:
    base = clause_package_base(clause)
    if base is None:
        return None
    start = base + int(pos)
    return [start, start + max(0, int(length))]


def clause_local_for_package_char(clause: dict[str, Any] | None, pkg_start: int) -> int | None:
    base = clause_package_base(clause)
    if base is None:
        return None
    return max(0, int(pkg_start) - base)


def span_containing_package_char(
    clause: dict[str, Any] | None, pkg_pos: int
) -> dict[str, Any] | None:
    spans = clause_spans(clause)
    pos = int(pkg_pos)
    for span in spans:
        char = span.get("char")
        if isinstance(char, list) and len(char) == 2 and int(char[0]) <= pos < int(char[1]):
            return span
    for span in spans:
        char = span.get("char")
        if isinstance(char, list) and len(char) == 2 and int(char[0]) <= pos <= int(char[1]):
            return span
    return spans[0] if spans else None
