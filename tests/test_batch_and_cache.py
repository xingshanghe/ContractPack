"""Batch T2 + sqlite cache optimization tests."""

from __future__ import annotations

from pathlib import Path

from contractpack.config import load_config
from contractpack.models.adapters.fake import FakeAdapter
from contractpack.models.types import Block
from contractpack.rules.loader import load_rule_pack
from contractpack.rules.numbering import score_heading
from contractpack.s3_structure import structure_blocks
from contractpack.tasks.cache import CacheEntry, SqliteCache, build_cache
from contractpack.tasks.executor import TaskExecutor, UnitInput
from contractpack.tasks.prompts import PromptRegistry
from contractpack.tasks.registry import get_default_registry
from contractpack.tasks.telemetry import TelemetryRecorder


def _executor(fake: FakeAdapter | None = None, cache=None) -> tuple[TaskExecutor, FakeAdapter]:
    cfg = load_config(sets=["parse.models=true"])
    gateway = fake or FakeAdapter()
    if "is_heading" not in gateway.default_by_task:
        gateway.set_default(
            "is_heading",
            {"output": {"is_heading": True, "level": 2, "confidence": 0.9}},
        )
    ex = TaskExecutor(
        config=cfg,
        registry=get_default_registry().apply_config(cfg),
        gateway=gateway,
        prompts=PromptRegistry(),
        cache=cache or build_cache(enabled=True, backend="memory", dir_path="."),
        telemetry=TelemetryRecorder(log_jsonl=False),
    )
    return ex, gateway


def test_run_many_batches_into_one_gateway_call() -> None:
    ex, gateway = _executor()
    units = [
        UnitInput(unit_id="b1", ctx={"text": "付款安排", "prev": "", "next": "甲方付款。"}),
        UnitInput(unit_id="b2", ctx={"text": "交付期限", "prev": "", "next": "三十日内。"}),
        UnitInput(unit_id="b3", ctx={"text": "保密义务", "prev": "", "next": "双方保密。"}),
    ]
    outcomes = ex.run_many("is_heading", units)
    assert len(outcomes) == 3
    assert all(o.status == "accepted" for o in outcomes)
    assert gateway.call_count() == 1
    assert gateway.calls[0].metadata.get("batch_ids") == ["b1", "b2", "b3"]


def test_run_many_falls_back_when_batch_invalid() -> None:
    from contractpack.models.gateway import ModelResult

    calls = {"n": 0}

    class _Seq(FakeAdapter):
        def invoke(self, req):  # type: ignore[no-untyped-def]
            calls["n"] += 1
            if calls["n"] == 1:
                return ModelResult(
                    output=None,
                    raw="{bad",
                    model=req.model,
                    model_ver=req.model_ver,
                    tokens_in=1,
                    tokens_out=1,
                    finish="stop",
                    latency_ms=1,
                    prompt_hash=req.prompt_hash,
                    cache="miss",
                    error=None,
                )
            return super().invoke(req)

    seq = _Seq()
    seq.set_default(
        "is_heading",
        {"output": {"is_heading": False, "level": None, "confidence": 0.7}},
    )
    ex, _ = _executor(seq)
    units = [
        UnitInput(unit_id="a", ctx={"text": "甲", "prev": "", "next": ""}),
        UnitInput(unit_id="b", ctx={"text": "乙", "prev": "", "next": ""}),
    ]
    outcomes = ex.run_many("is_heading", units)
    assert len(outcomes) == 2
    assert all(o.status == "accepted" for o in outcomes)
    assert calls["n"] == 3  # 1 batch + 2 singles


def test_number_hit_skips_t2_even_if_below_high_threshold() -> None:
    rules = load_rule_pack()
    cfg = load_config(sets=["parse.models=true", "parse.heading_threshold=0.95"])
    fake = FakeAdapter()
    fake.set_default(
        "is_heading",
        {"output": {"is_heading": True, "level": 1, "confidence": 0.9}},
    )
    ex, gateway = _executor(fake)
    # Rebind parse thresholds onto executor's config via structure_blocks parse arg.
    blocks = [
        Block(id="b1", page=1, type="paragraph", text="第一条 合同标的", order=0),
        Block(id="b2", page=1, type="paragraph", text="甲方委托乙方。", order=1),
    ]
    score = score_heading(blocks[0], rules.numbering)
    assert score.hit is not None
    assert score.score < cfg.parse.heading_threshold
    result = structure_blocks(blocks, rules=rules, parse=cfg.parse, executor=ex)
    assert result.t2_calls == 0
    assert gateway.call_count() == 0
    assert any(c.number.startswith("第") or "条" in c.key for c in result.clauses)


def test_structure_batches_multiple_ambiguous() -> None:
    rules = load_rule_pack()
    cfg = load_config(sets=["parse.models=true"])
    fake = FakeAdapter()
    fake.set_default(
        "is_heading",
        {"output": {"is_heading": True, "level": 2, "confidence": 0.85}},
    )
    ex, gateway = _executor(fake)
    # style + short_line ⇒ score 0.35 → ambiguous band (needs T2).
    blocks = [
        Block(id="b1", page=1, type="heading", text="付款安排", order=0, style={"h": 2}),
        Block(id="b2", page=1, type="paragraph", text="甲方应支付。", order=1),
        Block(id="b3", page=1, type="heading", text="交付期限", order=2, style={"h": 2}),
        Block(id="b4", page=1, type="paragraph", text="三十日内交付。", order=3),
        Block(id="b5", page=1, type="heading", text="保密义务", order=4, style={"h": 2}),
        Block(id="b6", page=1, type="paragraph", text="双方保密。", order=5),
    ]
    result = structure_blocks(blocks, rules=rules, parse=cfg.parse, executor=ex)
    assert result.stats.get("ambiguous", 0) >= 2
    assert result.stats.get("t2_batches", 0) == 1
    assert gateway.call_count() == 1  # batched


def test_sqlite_cache_persists_across_instances(tmp_path: Path) -> None:
    cache1 = SqliteCache(tmp_path)
    entry = CacheEntry(
        key="k1",
        task_id="is_heading",
        model_ver="m@1",
        prompt_hash="sha256:p",
        output={"is_heading": True, "level": 1, "confidence": 0.9},
        output_hash="h",
        tokens_in=10,
        tokens_out=5,
        status="accepted",
    )
    cache1.put(entry)
    cache2 = SqliteCache(tmp_path)
    hit = cache2.get("k1")
    assert hit is not None
    assert hit.output["is_heading"] is True
    assert cache2.stats()["backend"] == "sqlite"
    assert cache2.stats()["entries"] == 1
