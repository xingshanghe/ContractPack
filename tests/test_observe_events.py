"""Progress event bus + run_to_dir events.jsonl."""

from __future__ import annotations

import json
from pathlib import Path

from contractpack.engine import run_to_dir
from contractpack.observe.events import FanoutSink, JsonlSink, NullSink, QueueSink, make_event


FIXTURES = Path(__file__).parent / "fixtures"


def test_jsonl_and_queue_fanout(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    q = QueueSink()
    sink = FanoutSink([JsonlSink(path), q, NullSink()])
    sink.emit(make_event("stage_started", stage="S0", run_id="run_x"))
    sink.emit(make_event("counts", stage="S2", pages=3, blocks=10))

    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["type"] == "stage_started"
    assert first["stage"] == "S0"
    assert q.queue.qsize() == 2


def test_run_to_dir_writes_events(tmp_path: Path) -> None:
    out = tmp_path / "out"
    pkg = run_to_dir(
        FIXTURES / "sample.docx",
        out,
        units=True,
        no_model=True,
    )
    events_path = out / "trace" / "events.jsonl"
    assert events_path.is_file()
    types = [json.loads(line)["type"] for line in events_path.read_text().splitlines() if line.strip()]
    assert "run_started" in types
    assert "run_finished" in types
    assert "stage_started" in types
    assert "stage_finished" in types
    assert pkg["package_id"].startswith("pkg_")
    finished = next(
        json.loads(line)
        for line in events_path.read_text().splitlines()
        if '"run_finished"' in line
    )
    assert finished["data"]["package_id"] == pkg["package_id"]


def test_observe_cli_without_textual(capsys) -> None:
    from contractpack.cli import main
    from contractpack.observe import tui

    # Force "missing" path without uninstalling if present.
    orig = tui.textual_available
    tui.textual_available = lambda: False  # type: ignore[assignment]
    try:
        code = main(["observe", "run", "x.docx", "--out", "out_x"])
        assert code == 2
        err = capsys.readouterr().err
        assert "textual" in err.lower() or "contractpack[observe]" in err
    finally:
        tui.textual_available = orig  # type: ignore[assignment]
