"""doc_role semantic routing: parameter plumbing, resolve_rules, role overlays."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from contractpack.cli import main
from contractpack.config import ConfigError, load_config
from contractpack.engine import Engine, run_to_dir
from contractpack.errors import ReasonCode
from contractpack.rules import resolve_rules

FIXTURES = Path(__file__).parent / "fixtures"


def test_default_doc_role_is_contract() -> None:
    cfg = load_config(no_model=True)
    assert cfg.parse.doc_role == "contract"


def test_invalid_doc_role_rejected() -> None:
    with pytest.raises(ConfigError) as exc:
        load_config(sets=["parse.doc_role=invoice"], no_model=True)
    assert exc.value.reason in {ReasonCode.CONFIG_INVALID, ReasonCode.CONFIG_UNKNOWN_KEY}


def test_package_includes_doc_role(tmp_path: Path) -> None:
    pkg = run_to_dir(FIXTURES / "sample.docx", tmp_path / "default")
    assert pkg["document"]["doc_role"] == "contract"
    Engine().verify(pkg)


def test_cli_doc_role_bid_response(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "bid"
    assert (
        main(
            [
                "--no-model",
                "run",
                str(FIXTURES / "sample.docx"),
                "--out",
                str(out),
                "--doc-role",
                "bid_response",
            ]
        )
        == 0
    )
    summary = json.loads(capsys.readouterr().out)
    assert summary["ok"] is True
    pkg = json.loads((out / "contract-package.json").read_text(encoding="utf-8"))
    assert pkg["document"]["doc_role"] == "bid_response"
    assert pkg["run"]["versions"].get("doc_role") == "bid_response"
    Engine().verify(pkg)


def test_resolve_rules_records_same_pack_for_all_roles() -> None:
    contract = resolve_rules("contract")
    tender = resolve_rules("tender")
    bid = resolve_rules("bid_response")
    assert contract.rules_ver == tender.rules_ver == bid.rules_ver
    assert contract.doc_role == "contract"
    assert tender.doc_role == "tender"
    assert bid.doc_role == "bid_response"


def test_bid_response_overlay_adds_slots() -> None:
    contract = resolve_rules("contract")
    bid = resolve_rules("bid_response")
    assert "bid" in bid.slots
    assert "bid" not in contract.slots


def test_tender_overlay_adds_slots() -> None:
    contract = resolve_rules("contract")
    tender = resolve_rules("tender")
    assert "tender" in tender.slots
    assert "tender" not in contract.slots


def test_resolve_rules_returns_defensive_copy() -> None:
    a = resolve_rules("bid_response")
    a.slots["injected"] = {"name": "injected"}
    b = resolve_rules("bid_response")
    assert "injected" not in b.slots


def test_package_diff_includes_doc_role() -> None:
    from contractpack.artifacts import package_diff

    a = {"document": {"doc_role": "contract"}, "package_hash": "aa"}
    b = {"document": {"doc_role": "tender"}, "package_hash": "bb"}
    diff = package_diff(a, b)
    assert diff["doc_role"]["a"] == "contract"
    assert diff["doc_role"]["b"] == "tender"
    assert diff["doc_role"]["equal"] is False


def test_engine_versions_include_doc_role() -> None:
    eng = Engine.from_config(sets=["parse.doc_role=tender"], no_model=True)
    parsed = eng.parse(FIXTURES / "sample.docx")
    assert parsed.doc_role == "tender"
    assert parsed.versions.get("doc_role") == "tender"
    pkg = eng.package(parsed)
    assert pkg["document"]["doc_role"] == "tender"
