"""Engine auto mode: rules-first, escalate when quality gates fire."""

from __future__ import annotations

from pathlib import Path

from contractpack.config import load_config
from contractpack.engine import Engine
from contractpack.models.adapters.fake import FakeAdapter

FIXTURES = Path(__file__).parent / "fixtures"


def test_auto_clean_docx_stays_rules_only() -> None:
    """Default auto + fake-only stack: no usable models → rules path."""
    eng = Engine.from_config()
    doc = eng.parse(FIXTURES / "sample.docx")
    assert doc.models_enabled is False
    assert "models_mode" not in doc.versions  # omit when models did not run
    assert not any(str(w).startswith("model_escalated:") for w in doc.warnings)
    assert len(doc.clauses) >= 3


def test_auto_escalates_when_policy_fires(monkeypatch) -> None:
    cfg = load_config(sets=["parse.models=auto"])
    fake = FakeAdapter()
    fake.set_default(
        "is_heading",
        {"output": {"is_heading": True, "level": 1, "confidence": 0.85}},
    )
    eng = Engine(cfg, gateway=fake)

    monkeypatch.setattr(
        "contractpack.engine.needs_model_escalation",
        lambda **_kwargs: (True, ["ambiguous_ratio"]),
    )

    doc = eng.parse(FIXTURES / "sample.docx")
    assert doc.models_enabled is True
    assert doc.versions.get("models_mode") == "auto"
    assert any(str(w).startswith("model_escalated:ambiguous_ratio") for w in doc.warnings)
    assert eng.executor is not None


def test_auto_without_gateway_ignores_policy_fire(monkeypatch) -> None:
    """Fake-only default stack is not usable; even if policy fires, stay rules-only."""
    eng = Engine.from_config()  # auto, no injected gateway
    monkeypatch.setattr(
        "contractpack.engine.needs_model_escalation",
        lambda **_kwargs: (True, ["ambiguous_ratio"]),
    )
    doc = eng.parse(FIXTURES / "sample.docx")
    assert doc.models_enabled is False
    assert not any(str(w).startswith("model_escalated:") for w in doc.warnings)


def test_on_mode_uses_models_immediately() -> None:
    cfg = load_config(sets=["parse.models=on"])
    fake = FakeAdapter()
    fake.set_default(
        "is_heading",
        {"output": {"is_heading": True, "level": 1, "confidence": 0.9}},
    )
    eng = Engine(cfg, gateway=fake)
    assert eng.executor is not None
    doc = eng.parse(FIXTURES / "sample.docx")
    assert doc.models_enabled is True
    assert doc.versions.get("models_mode") == "on"


def test_auto_escalate_keeps_rules_on_executor_failure(monkeypatch) -> None:
    cfg = load_config(sets=["parse.models=auto"])
    eng = Engine(cfg, gateway=object())

    monkeypatch.setattr(
        "contractpack.engine.needs_model_escalation",
        lambda **_kwargs: (True, ["ambiguous_ratio"]),
    )

    def boom() -> None:
        raise RuntimeError("gateway down")

    monkeypatch.setattr(eng, "_ensure_executor", boom)
    doc = eng.parse(FIXTURES / "sample.docx")
    assert doc.models_enabled is False
    assert any(str(w).startswith("model_escalate_failed:") for w in doc.warnings)
    assert len(doc.clauses) >= 1
