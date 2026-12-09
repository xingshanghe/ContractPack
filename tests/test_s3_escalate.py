"""Document-level model escalation policy."""

from __future__ import annotations

from contractpack.models.types import RoutePlan
from contractpack.s3_escalate import needs_model_escalation


def _route(tier: str = "A", adapters: list[str] | None = None) -> RoutePlan:
    return RoutePlan(
        route_id="r_test",
        adapter_chain=adapters or ["docx_ooxml"],
        page_routes={"1-end": "docx"},
        tier=tier,  # type: ignore[arg-type]
        expected_warnings=[],
        probe={},
        fallbacks=[],
        explain=[],
    )


def test_clean_doc_no_escalation() -> None:
    need, reasons = needs_model_escalation(
        stats={"blocks": 40, "ambiguous": 1, "headings": 8, "orphans": 2},
        route=_route("A"),
        warnings=[],
    )
    assert need is False
    assert reasons == []


def test_ambiguous_ratio_triggers() -> None:
    need, reasons = needs_model_escalation(
        stats={"blocks": 40, "ambiguous": 4, "headings": 5, "orphans": 0},
        route=_route("A"),
        warnings=[],
    )
    assert need is True
    assert "ambiguous_ratio" in reasons


def test_no_headings_on_large_doc_triggers() -> None:
    need, reasons = needs_model_escalation(
        stats={"blocks": 20, "ambiguous": 0, "headings": 0, "orphans": 0},
        route=_route("A"),
        warnings=[],
    )
    assert need is True
    assert "no_headings" in reasons


def test_orphan_ratio_triggers() -> None:
    need, reasons = needs_model_escalation(
        stats={"blocks": 20, "ambiguous": 0, "headings": 3, "orphans": 6},
        route=_route("A"),
        warnings=[],
    )
    assert need is True
    assert "orphan_ratio" in reasons


def test_tier_c_triggers() -> None:
    need, reasons = needs_model_escalation(
        stats={"blocks": 10, "ambiguous": 0, "headings": 2, "orphans": 0},
        route=_route("C", ["pdf_render", "ocr_planned"]),
        warnings=["ocr_planned"],
    )
    assert need is True
    assert "tier_c" in reasons


def test_ocr_gap_on_tier_b_triggers() -> None:
    need, reasons = needs_model_escalation(
        stats={"blocks": 10, "ambiguous": 0, "headings": 2, "orphans": 0},
        route=_route("B"),
        warnings=["ocr_not_executed"],
    )
    assert need is True
    assert "ocr_gap" in reasons
