"""FakeGateway + TaskExecutor state machine tests."""

from __future__ import annotations

from contractpack.config import load_config
from contractpack.hashing import package_hash
from contractpack.models.adapters.fake import FakeAdapter
from contractpack.tasks.cache import MemoryCache
from contractpack.tasks.executor import TaskExecutor, UnitInput
from contractpack.tasks.prompts import PromptRegistry
from contractpack.tasks.registry import get_default_registry
from contractpack.tasks.telemetry import ModelRun, TelemetryRecorder, sort_model_runs


def _executor(fake: FakeAdapter | None = None) -> tuple[TaskExecutor, FakeAdapter]:
    cfg = load_config(sets=["parse.models=true"])
    gateway = fake or FakeAdapter()
    if "is_heading" not in gateway.default_by_task:
        gateway.set_default(
            "is_heading",
            {"output": {"is_heading": True, "level": 2, "confidence": 0.95}},
        )
    ex = TaskExecutor(
        config=cfg,
        registry=get_default_registry().apply_config(cfg),
        gateway=gateway,
        prompts=PromptRegistry(),
        cache=MemoryCache(),
        telemetry=TelemetryRecorder(log_jsonl=False),
    )
    return ex, gateway


def test_budget_gate_before_call() -> None:
    ex, gateway = _executor()
    unit = UnitInput(
        unit_id="u1",
        ctx={"text": "x" * 50000, "prev": "", "next": ""},
    )
    out = ex.run("is_heading", unit)
    assert out.status == "abstained"
    assert out.reason_code == "budget_violation"
    assert gateway.call_count() == 0


def test_evidence_failure_no_retry() -> None:
    fake = FakeAdapter()
    fake.set_default(
        "is_heading",
        {
            "output": {
                "is_heading": True,
                "level": 2,
                "confidence": 0.9,
                "_inject": "wrong_span",
            }
        },
    )
    ex, gateway = _executor(fake)
    out = ex.run(
        "is_heading",
        UnitInput(unit_id="u1", ctx={"text": "第二条 付款", "prev": "", "next": ""}),
    )
    assert out.status == "abstained"
    assert out.reason_code == "evidence_mismatch"
    assert gateway.call_count() == 1


def test_max_three_calls_invalid_json() -> None:
    fake = FakeAdapter()
    key = FakeAdapter.fixture_key("is_heading", "uh")
    fake.register(
        key,
        [
            {"inject": "invalid_json"},
            {"inject": "invalid_json"},
            {"inject": "invalid_json"},
        ],
    )
    ex, gateway = _executor(fake)
    out = ex.run(
        "is_heading",
        UnitInput(
            unit_id="u1",
            unit_hash="uh",
            ctx={"text": "第二条", "prev": "", "next": ""},
        ),
    )
    assert out.status == "abstained"
    assert out.reason_code == "model_output_invalid"
    assert gateway.call_count() <= 3


def test_accept_and_model_runs_sort_stable_for_hash() -> None:
    ex, gateway = _executor()
    out = ex.run(
        "is_heading",
        UnitInput(unit_id="u1", ctx={"text": "第二条 付款", "prev": "一", "next": "正文"}),
    )
    assert out.status == "accepted"
    assert gateway.call_count() == 1
    runs = [ModelRun(**r) for r in ex.telemetry.package_runs()]
    forward = [r.to_package_dict() for r in sort_model_runs(runs)]
    backward = [r.to_package_dict() for r in sort_model_runs(list(reversed(runs)))]
    assert package_hash({"model_runs": forward}) == package_hash({"model_runs": backward})
