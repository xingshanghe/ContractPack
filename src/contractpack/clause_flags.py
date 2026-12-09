"""Clause projection helpers shared by S6 units and observe UI."""

from __future__ import annotations

from typing import Any, Mapping

_SEP = " \t.、:："


def _get(clause: Any, key: str, default: Any = None) -> Any:
    if isinstance(clause, Mapping):
        return clause.get(key, default)
    return getattr(clause, key, default)


def _norm_ws(text: str) -> str:
    return " ".join(str(text or "").split())


def _has_label_boundary(line: str, label: str) -> bool:
    """True when ``line`` starts with ``label`` at a heading boundary."""
    if not label or not line.startswith(label):
        return False
    if len(line) == len(label):
        return True
    return line[len(label)] in _SEP


def strip_heading_prefix(
    text: str,
    *,
    number: str = "",
    title: str = "",
    key: str = "",
) -> str:
    """Remove a leading heading label from clause text; return remaining body.

    Mirrors S3 ``_split_title``: strip ``number``/``key``, then separators
    (``.、:：``), then ``title``. Works for ``5 标题``, ``5. 标题``, ``5、标题``.
    """
    raw = str(text or "").strip()
    if not raw:
        return ""
    number = str(number or "").strip()
    title = str(title or "").strip()
    key = str(key or "").strip()

    first, _, rest_lines = raw.partition("\n")
    line = first.strip()

    labels = [lab for lab in (number, key) if lab]
    # Prefer the longer label so ``10`` wins over ``1``.
    for lab in sorted(set(labels), key=len, reverse=True):
        if _has_label_boundary(line, lab):
            line = line[len(lab) :].lstrip(_SEP)
            break

    if title and _has_label_boundary(line, title):
        line = line[len(title) :].lstrip(_SEP)
    elif title and line == title:
        line = ""

    if rest_lines:
        return f"{line}\n{rest_lines}".strip() if line else rest_lines.strip()
    return line


def is_title_only_parent(clause: Any) -> bool:
    """True when clause is a structural heading with children and no body beyond the title.

    Leaves (no children) are never treated as title-only parents, even if short,
    so they still receive retrieval units.
    """
    children = _get(clause, "children") or []
    if not children:
        return False
    text = str(_get(clause, "text") or "")
    number = str(_get(clause, "number") or "")
    title = str(_get(clause, "title") or "")
    key = str(_get(clause, "key") or "")
    body = strip_heading_prefix(text, number=number, title=title, key=key)
    body_n = _norm_ws(body)
    if not body_n:
        return True
    # Belt-and-suspenders if title strip missed a separator variant.
    return bool(title) and body_n == _norm_ws(title)
