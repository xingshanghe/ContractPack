"""S0–S2 --no-model output must match frozen W1 package hashes."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from contractpack.engine import Engine

FIXTURES = Path(__file__).parent / "fixtures"
BASELINES = json.loads(
    (Path(__file__).parent / "baselines" / "package_hashes_0_1_0.json").read_text(encoding="utf-8")
)


def test_s0_s2_no_model_matches_w1_baseline(tmp_path: Path) -> None:
    """W1 baseline: stages limited to S0–S2 (S3+ would fill clauses)."""
    for name, expected in BASELINES.items():
        eng = Engine.from_config(no_model=True)
        eng.settings = replace(
            eng.settings,
            parse=replace(eng.settings.parse, stages=("S0", "S1", "S2")),
            # Geometry enrich changes block bbox / warnings; keep baseline hash stable.
            route=replace(eng.settings.route, pdf_geometry="off"),
        )
        parsed = eng.parse(FIXTURES / name)
        pkg = eng.package(parsed)
        eng.verify(pkg)
        assert pkg["package_hash"] == expected, name
        assert pkg["clauses"] == []
        assert "model_runs" not in pkg["run"]
