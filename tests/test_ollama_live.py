"""Optional live Ollama smoke tests. Skip unless CONTRACTPACK_OLLAMA=1."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from contractpack.cli import main
from contractpack.config import load_config
from contractpack.models.factory import build_gateway
from contractpack.models.gateway import ModelRequest

pytestmark = pytest.mark.skipif(
    os.environ.get("CONTRACTPACK_OLLAMA") != "1",
    reason="set CONTRACTPACK_OLLAMA=1 to run live Ollama tests",
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_ollama_health_and_json_invoke() -> None:
    cfg = load_config(profile="ollama")
    gw = build_gateway(cfg)
    assert gw.health() is True
    req = ModelRequest(
        task_id="is_heading",
        task_ver="1.0",
        alias="small",
        model=cfg.models.aliases["small"].model,
        model_ver=cfg.models.aliases["small"].model_ver,
        prompt='Classify: "第一条 总则". Return JSON {"is_heading":true,"level":1,"confidence":0.9}',
        prompt_hash="sha256:ollama-smoke",
        output_schema={"type": "object"},
        input_tokens_est=40,
        budget_in=200,
        budget_out=80,
        temperature=0.0,
        seed=7,
        grammar="json_schema",
    )
    res = gw.invoke(req)
    assert res.error is None
    assert isinstance(res.output, dict)
    assert "is_heading" in res.output


def test_ollama_pipeline_forces_t2(tmp_path: Path, capsys) -> None:
    # Push mid-score headings into the ambiguous band so T2 fires.
    code = main(
        [
            "--profile",
            "ollama",
            "--set",
            "parse.heading_threshold=0.99",
            "--set",
            "parse.heading_ambiguous_low=0.01",
            "run",
            str(FIXTURES / "sample.docx"),
            "--out",
            str(tmp_path),
            "--units",
        ]
    )
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["ok"] is True
    pkg = json.loads((tmp_path / "contract-package.json").read_text(encoding="utf-8"))
    runs = (pkg.get("run") or {}).get("model_runs") or []
    assert runs, "expected at least one model_run against Ollama"
    assert any(r.get("status") == "accepted" for r in runs)
    assert any(r.get("model", "").startswith("llama3.2") for r in runs)
