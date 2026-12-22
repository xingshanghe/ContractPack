"""File-space anchors: TextQuote soft selectors + optional PDF bbox enrich."""

from __future__ import annotations

from contractpack.anchors.quote import (
    ANCHOR_VER,
    COORD_PDF_USER_SPACE,
    enrich_span,
    quote_from_region,
)
from contractpack.anchors.resolve import ResolveHit, ResolveResult, resolve_anchor

__all__ = [
    "ANCHOR_VER",
    "COORD_PDF_USER_SPACE",
    "ResolveHit",
    "ResolveResult",
    "enrich_span",
    "quote_from_region",
    "resolve_anchor",
]
