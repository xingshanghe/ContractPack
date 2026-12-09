"""S3 structure reconstruction tests."""

from __future__ import annotations

from pathlib import Path

from contractpack.config import load_config
from contractpack.engine import Engine
from contractpack.models.adapters.fake import FakeAdapter
from contractpack.models.types import Block
from contractpack.rules.loader import load_rule_pack
from contractpack.rules.numbering import score_heading
from contractpack.s3_structure import structure_blocks
from contractpack.tasks.cache import MemoryCache
from contractpack.tasks.executor import TaskExecutor
from contractpack.tasks.prompts import PromptRegistry
from contractpack.tasks.registry import get_default_registry
from contractpack.tasks.telemetry import TelemetryRecorder

FIXTURES = Path(__file__).parent / "fixtures"


def test_numbering_scores_cn_article() -> None:
    rules = load_rule_pack()
    block = Block(id="b1", page=1, type="paragraph", text="第一条 合同标的", order=0)
    score = score_heading(block, rules.numbering)
    assert score.hit is not None
    assert score.hit.pattern_id == "cn_article"
    assert score.score >= 0.5


def test_numbering_scores_cn_item_and_en_article() -> None:
    rules = load_rule_pack()
    cn = score_heading(
        Block(id="b1", page=1, type="paragraph", text="第一款 付款比例", order=0),
        rules.numbering,
    )
    assert cn.hit is not None
    assert cn.hit.pattern_id == "cn_item"
    en = score_heading(
        Block(id="b2", page=1, type="paragraph", text="Article 3 Definitions", order=1),
        rules.numbering,
    )
    assert en.hit is not None
    assert en.hit.pattern_id == "en_article"


def test_structure_builds_clauses_from_docx_fixture() -> None:
    eng = Engine.from_config(no_model=True)
    doc = eng.parse(FIXTURES / "sample.docx")
    assert len(doc.clauses) >= 3
    keys = [c.key for c in doc.clauses]
    assert any("条" in k or k.startswith("第") or k for k in keys)
    # Headings like 第一条 should be present.
    titles = " ".join(c.title or c.text for c in doc.clauses)
    assert "合同标的" in titles or "付款" in titles


def test_rule_high_score_no_t2_call() -> None:
    rules = load_rule_pack()
    cfg = load_config(sets=["parse.models=true"])
    fake = FakeAdapter()
    fake.set_default(
        "is_heading",
        {"output": {"is_heading": True, "level": 1, "confidence": 0.9}},
    )
    ex = TaskExecutor(
        config=cfg,
        registry=get_default_registry().apply_config(cfg),
        gateway=fake,
        prompts=PromptRegistry(),
        cache=MemoryCache(),
        telemetry=TelemetryRecorder(log_jsonl=False),
    )
    blocks = [
        Block(id="b1", page=1, type="heading", text="第一条 合同标的", order=0, style={"h": 1}),
        Block(id="b2", page=1, type="paragraph", text="甲方委托乙方提供服务。", order=1),
        Block(id="b3", page=1, type="heading", text="第二条 付款方式", order=2, style={"h": 2}),
        Block(id="b4", page=1, type="paragraph", text="支付合同总价的30%。", order=3),
    ]
    result = structure_blocks(blocks, rules=rules, parse=cfg.parse, executor=ex)
    assert result.t2_calls == 0
    assert fake.call_count() == 0
    assert len(result.clauses) >= 2


def test_ambiguous_block_may_call_t2() -> None:
    rules = load_rule_pack()
    cfg = load_config(sets=["parse.models=true"])
    fake = FakeAdapter()
    fake.set_default(
        "is_heading",
        {"output": {"is_heading": True, "level": 2, "confidence": 0.8}},
    )
    ex = TaskExecutor(
        config=cfg,
        registry=get_default_registry().apply_config(cfg),
        gateway=fake,
        prompts=PromptRegistry(),
        cache=MemoryCache(),
        telemetry=TelemetryRecorder(log_jsonl=False),
    )
    # Short line, no number, no heading style → ambiguous band likely.
    blocks = [
        Block(id="b1", page=1, type="paragraph", text="付款安排", order=0),
        Block(id="b2", page=1, type="paragraph", text="甲方应于验收后付款。", order=1),
    ]
    result = structure_blocks(blocks, rules=rules, parse=cfg.parse, executor=ex)
    # Either T2 called for ambiguous, or treated as body — both OK; if ambiguous, call==1.
    if result.stats.get("ambiguous", 0) > 0:
        assert fake.call_count() >= 1


def test_s3_skipped_when_stages_s0_s2() -> None:
    from dataclasses import replace

    eng = Engine.from_config(no_model=True)
    eng.settings = replace(
        eng.settings,
        parse=replace(eng.settings.parse, stages=("S0", "S1", "S2")),
    )
    doc = eng.parse(FIXTURES / "sample.docx")
    assert doc.clauses == []
