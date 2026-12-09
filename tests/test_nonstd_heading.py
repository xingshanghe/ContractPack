"""Phase-2 style heading + salvage/escalation regressions."""

from __future__ import annotations

from pathlib import Path

from contractpack.config import load_config
from contractpack.models.adapters.fake import FakeAdapter
from contractpack.models.types import Block
from contractpack.rules.loader import load_rule_pack
from contractpack.s3_escalate import needs_model_escalation
from contractpack.s3_structure import structure_blocks
from contractpack.tasks.cache import MemoryCache
from contractpack.tasks.executor import TaskExecutor
from contractpack.tasks.prompts import PromptRegistry
from contractpack.tasks.registry import get_default_registry
from contractpack.tasks.telemetry import TelemetryRecorder
from contractpack.models.types import RoutePlan

FIXTURES = Path(__file__).parent / "fixtures"


def test_bold_short_line_is_heading_rules_only() -> None:
    rules = load_rule_pack()
    cfg = load_config(no_model=True)
    blocks = [
        Block(
            id="b1",
            page=1,
            type="paragraph",
            text="付款安排",
            order=0,
            style={"bold": True},
        ),
        Block(
            id="b2",
            page=1,
            type="paragraph",
            text="甲方应于验收合格后十个工作日内支付合同价款。",
            order=1,
        ),
    ]
    result = structure_blocks(blocks, rules=rules, parse=cfg.parse, executor=None)
    assert len(result.clauses) >= 1
    assert any(c.source == "rule_style" for c in result.clauses)
    assert any("付款" in ((c.title or "") + c.text) for c in result.clauses)


def test_salvage_avoids_no_headings_escalation() -> None:
    rules = load_rule_pack()
    cfg = load_config(no_model=True)
    # Enough blocks to trip no_headings (>=15) if salvage did not bump headings.
    blocks = [
        Block(
            id=f"b{i}",
            page=1,
            type="paragraph",
            text=f"这是第{i}段说明双方权利义务的正文内容足够长。",
            order=i,
        )
        for i in range(16)
    ]
    result = structure_blocks(blocks, rules=rules, parse=cfg.parse, executor=None)
    assert result.clauses
    need, reasons = needs_model_escalation(
        stats=result.stats,
        route=RoutePlan(
            route_id="r_test",
            adapter_chain=["plain"],
            page_routes={"1-end": "plain"},
            tier="A",
            expected_warnings=[],
            probe={},
            fallbacks=[],
            explain=[],
        ),
        warnings=list(result.warnings),
    )
    assert "no_headings" not in reasons
    assert "orphan_ratio" not in reasons


def test_model_abstain_on_repair_matches_rules_only_keys() -> None:
    """Abstain path keeps auto.* keys — equivalent to phase-1 salvage identity."""
    rules = load_rule_pack()
    blocks = [
        Block(
            id="b1",
            page=1,
            type="paragraph",
            text="甲方委托乙方完成园区弱电系统集成与调试工作。",
            order=0,
        ),
        Block(
            id="b2",
            page=1,
            type="paragraph",
            text="合同价款按进度分期支付并在终验后结清尾款。",
            order=1,
        ),
    ]
    cfg_off = load_config(no_model=True)
    rules_only = structure_blocks(blocks, rules=rules, parse=cfg_off.parse, executor=None)

    fake = FakeAdapter()
    fake.set_default(
        "repair_numbering",
        {"inject": "invalid_json", "raw": "{not-json"},
    )
    cfg_on = load_config(sets=["parse.models=on"])
    ex = TaskExecutor(
        config=cfg_on,
        registry=get_default_registry().apply_config(cfg_on),
        gateway=fake,
        prompts=PromptRegistry(),
        cache=MemoryCache(),
        telemetry=TelemetryRecorder(log_jsonl=False),
    )
    with_model = structure_blocks(blocks, rules=rules, parse=cfg_on.parse, executor=ex)

    assert [c.key for c in rules_only.clauses] == [c.key for c in with_model.clauses]
    assert all(c.source == "orphan_salvage" for c in with_model.clauses)
