"""Phase-2 T3 repair_numbering wiring."""

from __future__ import annotations

from pathlib import Path

from contractpack.config import load_config
from contractpack.models.adapters.fake import FakeAdapter
from contractpack.models.types import Block, Clause
from contractpack.rules.loader import load_rule_pack
from contractpack.s3_repair_numbering import repair_clause_numbering
from contractpack.s3_structure import structure_blocks
from contractpack.tasks.cache import MemoryCache
from contractpack.tasks.executor import TaskExecutor
from contractpack.tasks.prompts import PromptRegistry
from contractpack.tasks.registry import get_default_registry
from contractpack.tasks.telemetry import TelemetryRecorder

FIXTURES = Path(__file__).parent / "fixtures"


def _executor(fake: FakeAdapter) -> TaskExecutor:
    cfg = load_config(sets=["parse.models=on"])
    return TaskExecutor(
        config=cfg,
        registry=get_default_registry().apply_config(cfg),
        gateway=fake,
        prompts=PromptRegistry(),
        cache=MemoryCache(),
        telemetry=TelemetryRecorder(log_jsonl=False),
    )


def test_repair_numbering_updates_auto_clause() -> None:
    fake = FakeAdapter()
    fake.set_default(
        "repair_numbering",
        {
            "output": {
                "number": "第三条",
                "level": 1,
                "parent_path": None,
                "confidence": 0.92,
            }
        },
    )
    cfg = load_config(sets=["parse.models=on"])
    clauses = [
        Clause(
            key="auto.1",
            uid="c1",
            text="双方应在验收合格后付款。",
            spans=[{"page": 1, "char": [0, 20]}],
            source="orphan_salvage",
            confidence=0.45,
        )
    ]
    out, warnings, calls = repair_clause_numbering(
        clauses, executor=_executor(fake), parse=cfg.parse
    )
    assert calls == 1
    assert out[0].key == "第三条"
    assert out[0].number == "第三条"
    assert out[0].source == "model"
    assert out[0].confidence >= 0.9
    assert not any("abstain" in w for w in warnings)


def test_repair_numbering_abstain_keeps_auto() -> None:
    fake = FakeAdapter()
    fake.set_default(
        "repair_numbering",
        {"output": {"number": "第三条", "level": 1, "confidence": 0.2}},
    )
    cfg = load_config(sets=["parse.models=on"])
    clauses = [
        Clause(
            key="auto.1",
            uid="c1",
            text="正文",
            spans=[{"page": 1, "char": [0, 2]}],
            source="orphan_salvage",
            confidence=0.45,
        )
    ]
    out, warnings, calls = repair_clause_numbering(
        clauses, executor=_executor(fake), parse=cfg.parse
    )
    assert calls == 1
    assert out[0].key == "auto.1"
    assert out[0].source == "orphan_salvage"
    # Executor may abstain on low_confidence before stage sees output.
    assert any("abstain" in w or "low_conf" in w for w in warnings)


def test_structure_with_model_repairs_salvaged_keys() -> None:
    fake = FakeAdapter()
    fake.set_default(
        "is_heading",
        {"output": {"is_heading": False, "level": None, "confidence": 0.1}},
    )
    fake.set_default(
        "repair_numbering",
        {
            "output": {
                "number": "第一条",
                "level": 1,
                "parent_path": None,
                "confidence": 0.95,
            }
        },
    )
    cfg = load_config(sets=["parse.models=on"])
    rules = load_rule_pack()
    blocks = [
        Block(
            id="b1",
            page=1,
            type="paragraph",
            text="甲方委托乙方提供技术服务并按约定支付费用。",
            order=0,
        ),
        Block(
            id="b2",
            page=1,
            type="paragraph",
            text="乙方应按期完成交付并保证服务质量符合标准。",
            order=1,
        ),
    ]
    result = structure_blocks(blocks, rules=rules, parse=cfg.parse, executor=_executor(fake))
    assert result.t3_calls >= 1
    assert any(c.number == "第一条" for c in result.clauses)


def test_standard_numbered_clauses_skip_t3() -> None:
    fake = FakeAdapter()
    fake.set_default(
        "repair_numbering",
        {"output": {"number": "第九十九条", "level": 1, "confidence": 0.99}},
    )
    cfg = load_config(sets=["parse.models=on"])
    rules = load_rule_pack()
    blocks = [
        Block(
            id="b1",
            page=1,
            type="heading",
            text="第一条 合同标的",
            order=0,
            style={"h": 1},
        ),
        Block(id="b2", page=1, type="paragraph", text="甲方委托乙方提供服务。", order=1),
        Block(
            id="b3",
            page=1,
            type="heading",
            text="第二条 付款方式",
            order=2,
            style={"h": 1},
        ),
        Block(id="b4", page=1, type="paragraph", text="支付合同总价的30%。", order=3),
    ]
    result = structure_blocks(blocks, rules=rules, parse=cfg.parse, executor=_executor(fake))
    assert result.t3_calls == 0
    keys = [c.key for c in result.clauses]
    assert any("第一条" in k or k.startswith("第") for k in keys)
    assert not any(c.number == "第九十九条" for c in result.clauses)
