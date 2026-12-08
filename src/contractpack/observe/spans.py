"""Turn events.jsonl into flame-chart spans for the replay UI."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Span:
    kind: str  # stage | model
    id: str
    label: str
    start_ms: int
    end_ms: int
    status: str | None = None
    stage: str | None = None
    parent: str | None = None
    data: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if not d.get("data"):
            d.pop("data", None)
        return {k: v for k, v in d.items() if v is not None}


def _parse_ts(ts: str | None) -> int | None:
    if not ts:
        return None
    text = ts.strip()
    # Support "...+08:00" / "Z"
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return int(datetime.fromisoformat(text).timestamp() * 1000)
    except ValueError:
        return None


def _flatten(ev: dict[str, Any]) -> dict[str, Any]:
    data = dict(ev.get("data") or {})
    for k, v in ev.items():
        if k not in {"type", "ts", "run_id", "stage", "message", "data"}:
            data[k] = v
    return data


def load_events(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def build_spans(events: list[dict[str, Any]], *, now_ms: int | None = None) -> dict[str, Any]:
    """Pair start/finish events into spans.

    Returns ``{t0, t1, spans, run_id, event_count}``.
    """
    if not events:
        return {"t0": 0, "t1": 0, "spans": [], "run_id": None, "event_count": 0}

    times: list[int] = []
    for ev in events:
        t = _parse_ts(ev.get("ts"))
        if t is not None:
            times.append(t)
    if not times:
        return {"t0": 0, "t1": 0, "spans": [], "run_id": None, "event_count": len(events)}

    t0 = min(times)
    t1 = max(times)
    if now_ms is not None and now_ms > t1:
        t1 = now_ms

    run_id = next((ev.get("run_id") for ev in events if ev.get("run_id")), None)
    spans: list[Span] = []

    open_stages: dict[str, tuple[int, dict[str, Any]]] = {}
    open_models: dict[str, tuple[int, dict[str, Any], str | None]] = {}

    def model_key(data: dict[str, Any]) -> str:
        return f"{data.get('task')}|{data.get('unit_id')}|{data.get('attempt')}"

    current_stage: str | None = None

    for ev in events:
        typ = ev.get("type")
        ts = _parse_ts(ev.get("ts"))
        if ts is None:
            continue
        data = _flatten(ev)
        stage = ev.get("stage") or data.get("stage")

        if typ == "stage_started" and stage:
            open_stages[stage] = (ts, data)
            current_stage = stage
        elif typ == "stage_finished" and stage:
            start, start_data = open_stages.pop(stage, (ts, data))
            end = max(ts, start)
            spans.append(
                Span(
                    kind="stage",
                    id=f"stage:{stage}:{start}",
                    label=str(stage),
                    start_ms=start - t0,
                    end_ms=end - t0,
                    status="ok",
                    stage=str(stage),
                    data={**start_data, **data},
                )
            )
            if current_stage == stage:
                current_stage = None
        elif typ == "model_started":
            key = model_key(data)
            # New attempt for same task+unit: close prior open as superseded.
            prefix = f"{data.get('task')}|{data.get('unit_id')}|"
            for k in list(open_models):
                if k.startswith(prefix) and k != key:
                    prev_start, prev_data, prev_stage = open_models.pop(k)
                    spans.append(
                        Span(
                            kind="model",
                            id=f"model:{k}:{prev_start}",
                            label=f"{prev_data.get('task') or 'model'}:retry",
                            start_ms=prev_start - t0,
                            end_ms=ts - t0,
                            status="retry",
                            stage=prev_stage,
                            parent=f"stage:{prev_stage}" if prev_stage else None,
                            data=prev_data,
                        )
                    )
            open_models[key] = (ts, data, current_stage)
        elif typ == "model_finished":
            key = model_key(data)
            opened = open_models.pop(key, None)
            if opened is None:
                # Fallback: match same task+unit any attempt (retry bumps).
                prefix = f"{data.get('task')}|{data.get('unit_id')}|"
                for k in list(open_models):
                    if k.startswith(prefix):
                        opened = open_models.pop(k)
                        key = k
                        break
            if opened is None:
                start, start_data, parent_stage = ts, data, current_stage
            else:
                start, start_data, parent_stage = opened
            end = max(ts, start)
            label = f"{data.get('task') or start_data.get('task') or 'model'}"
            unit = data.get("unit_id") or start_data.get("unit_id")
            if unit:
                short = str(unit)
                if short.startswith("batch:"):
                    short = "batch"
                label = f"{label}:{short}"
            status = str(data.get("status") or "unknown")
            spans.append(
                Span(
                    kind="model",
                    id=f"model:{key}:{start}",
                    label=label,
                    start_ms=start - t0,
                    end_ms=end - t0,
                    status=status,
                    stage=parent_stage,
                    parent=f"stage:{parent_stage}" if parent_stage else None,
                    data={**start_data, **data},
                )
            )

    # Close still-open spans at t1 (live / truncated)
    for stage, (start, data) in list(open_stages.items()):
        spans.append(
            Span(
                kind="stage",
                id=f"stage:{stage}:{start}",
                label=str(stage),
                start_ms=start - t0,
                end_ms=t1 - t0,
                status="running",
                stage=str(stage),
                data=data,
            )
        )
    for key, (start, data, parent_stage) in list(open_models.items()):
        label = f"{data.get('task') or 'model'}"
        unit = data.get("unit_id")
        if unit:
            short = str(unit)
            if short.startswith("batch:"):
                short = "batch"
            label = f"{label}:{short}"
        spans.append(
            Span(
                kind="model",
                id=f"model:{key}:{start}",
                label=label,
                start_ms=start - t0,
                end_ms=t1 - t0,
                status="running",
                stage=parent_stage,
                parent=f"stage:{parent_stage}" if parent_stage else None,
                data=data,
            )
        )

    spans.sort(key=lambda s: (s.start_ms, 0 if s.kind == "stage" else 1, s.label))
    return {
        "t0": t0,
        "t1": t1,
        "duration_ms": max(0, t1 - t0),
        "spans": [s.to_dict() for s in spans],
        "run_id": run_id,
        "event_count": len(events),
    }


def spans_from_events_path(path: str | Path, *, now_ms: int | None = None) -> dict[str, Any]:
    return build_spans(load_events(path), now_ms=now_ms)
