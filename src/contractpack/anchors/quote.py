"""TextQuote soft anchors (W3C-inspired exact/prefix/suffix)."""

from __future__ import annotations

from typing import Any

ANCHOR_VER = "a0.1.0"
COORD_PDF_USER_SPACE = "pdf_user_space"
COORD_PACKAGE = "package"

QUOTE_EXACT_MAX = 200
QUOTE_CTX_MAX = 40


def quote_from_region(
    full_text: str,
    start: int = 0,
    end: int | None = None,
    *,
    exact_max: int = QUOTE_EXACT_MAX,
    ctx_max: int = QUOTE_CTX_MAX,
) -> dict[str, str] | None:
    """Build a TextQuote selector from a slice of ``full_text``.

    Returns ``None`` when the exact slice is empty after strip.
    """
    text = full_text or ""
    if end is None:
        end = len(text)
    start = max(0, min(int(start), len(text)))
    end = max(start, min(int(end), len(text)))
    exact = text[start:end]
    if not exact.strip():
        return None
    if len(exact) > exact_max:
        exact = exact[:exact_max]
    prefix = text[max(0, start - ctx_max) : start]
    suffix = text[end : end + ctx_max]
    out: dict[str, str] = {"exact": exact}
    if prefix:
        out["prefix"] = prefix
    if suffix:
        out["suffix"] = suffix
    return out


def enrich_span(
    span: dict[str, Any],
    *,
    text: str,
    start: int = 0,
    end: int | None = None,
    coord_space: str | None = None,
) -> dict[str, Any]:
    """Return a new span dict with optional ``quote`` and ``coord_space``.

    Does not mutate ``span``. Adds ``coord_space`` when ``bbox`` is present
    (defaults to ``pdf_user_space`` unless ``coord_space`` is passed).
    """
    out = dict(span)
    quote = quote_from_region(text, start, end)
    if quote is not None:
        out["quote"] = quote
    if out.get("bbox") is not None:
        out["coord_space"] = coord_space or COORD_PDF_USER_SPACE
    return out
