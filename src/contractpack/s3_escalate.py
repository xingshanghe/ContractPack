"""Document-level decision: escalate S3 from rules-only to model-assisted."""

from __future__ import annotations

from typing import Any

from contractpack.models.types import RoutePlan

# Thresholds for auto escalation (rules-first pass stats).
_AMBIGUOUS_MIN = 3
_AMBIGUOUS_RATIO = 0.05
_NO_HEADING_BLOCKS = 15
_ORPHAN_RATIO = 0.25
_ORPHAN_MIN_BLOCKS = 10


def needs_model_escalation(
    *,
    stats: dict[str, Any],
    route: RoutePlan,
    warnings: list[str],
) -> tuple[bool, list[str]]:
    """Return (need, reasons) after a rules-only structure pass.

    Reasons are stable string codes for telemetry / package warnings.
    """
    blocks = max(int(stats.get("blocks") or 0), 0)
    ambiguous = int(stats.get("ambiguous") or 0)
    headings = int(stats.get("headings") or 0)
    orphans = int(stats.get("orphans") or 0)
    denom = max(blocks, 1)
    reasons: list[str] = []

    if ambiguous >= _AMBIGUOUS_MIN and (ambiguous / denom) >= _AMBIGUOUS_RATIO:
        reasons.append("ambiguous_ratio")
    if headings == 0 and blocks >= _NO_HEADING_BLOCKS:
        reasons.append("no_headings")
    if blocks >= _ORPHAN_MIN_BLOCKS and (orphans / denom) >= _ORPHAN_RATIO:
        reasons.append("orphan_ratio")
    if route.tier == "C":
        reasons.append("tier_c")
    warn_set = set(warnings)
    if route.tier in {"B", "C"} and (
        "ocr_not_executed" in warn_set or "ocr_planned" in warn_set
    ):
        reasons.append("ocr_gap")

    return bool(reasons), reasons
