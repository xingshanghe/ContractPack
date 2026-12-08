"""Trace + replay + artifact tests."""

from __future__ import annotations

import json
from pathlib import Path

from contractpack.cli import main
from contractpack.engine import Engine, run_to_dir

FIXTURES = Path(__file__).parent / "fixtures"


def test_run_writes_artifacts_and_trace_works(tmp_path: Path) -> None:
    pkg = run_to_dir(FIXTURES / "sample.docx", tmp_path, no_model=True, units=True)
    assert (tmp_path / "trace" / "stages" / "S3.json").is_file()
    assert (tmp_path / "checkpoints" / "S2").is_dir()
    assert list((tmp_path / "checkpoints" / "S2").glob("page-*.json"))

    key = pkg["clauses"][0]["key"]
    eng = Engine()
    traced = eng.trace(tmp_path, clause_key=key)
    assert traced["clause_key"] == key
    assert traced["spans"]
    assert traced["traceable"] is True


def test_replay_cache_mode_equal(tmp_path: Path) -> None:
    run_to_dir(FIXTURES / "sample.docx", tmp_path, no_model=True, units=True)
    eng = Engine()
    result = eng.replay(tmp_path, mode="cache")
    assert result["ok"] is True
    assert result["equal"] is True
    assert result["package_hash"]


def test_replay_rerun_diff(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    run_to_dir(FIXTURES / "sample.docx", first, no_model=True, units=True)
    eng = Engine.from_config(no_model=True)
    result = eng.replay(
        first,
        mode="rerun",
        source_path=FIXTURES / "sample.docx",
        out_dir=second,
    )
    assert result["ok"] is True
    assert result["diff"]["package_hash"]["equal"] is True
    assert (second / "contract-package.json").is_file()
    manifest = json.loads((second / "run-manifest.json").read_text(encoding="utf-8"))
    assert manifest.get("replay_of")


def test_replay_rerun_uses_manifest_source(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    run_to_dir(FIXTURES / "sample.docx", first, no_model=True, units=True)
    eng = Engine.from_config(no_model=True)
    result = eng.replay(first, mode="rerun", out_dir=second)
    assert result["ok"] is True
    assert result["diff"]["package_hash"]["equal"] is True


def test_cli_trace_and_replay(tmp_path: Path, capsys) -> None:
    assert main(["--no-model", "run", str(FIXTURES / "sample.docx"), "--out", str(tmp_path)]) == 0
    pkg = json.loads((tmp_path / "contract-package.json").read_text(encoding="utf-8"))
    key = pkg["clauses"][0]["key"]
    capsys.readouterr()
    assert main(["trace", str(tmp_path), "--clause", key]) == 0
    traced = json.loads(capsys.readouterr().out)
    assert traced["clause_key"] == key
    assert main(["replay", str(tmp_path), "--mode", "cache"]) == 0
    replayed = json.loads(capsys.readouterr().out)
    assert replayed["equal"] is True
