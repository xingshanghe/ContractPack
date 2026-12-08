"""Progress event bus — stdlib only, model-agnostic."""

from __future__ import annotations

import json
import queue
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class ProgressEvent:
    """One observation event (stage / model / counts / lifecycle)."""

    type: str
    ts: str = field(default_factory=_now_iso)
    run_id: str | None = None
    stage: str | None = None
    message: str | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        # Drop empty optional noise for compact JSONL.
        return {k: v for k, v in d.items() if v is not None and v != {}}


def make_event(
    type: str,
    *,
    run_id: str | None = None,
    stage: str | None = None,
    message: str | None = None,
    **data: Any,
) -> ProgressEvent:
    return ProgressEvent(
        type=type,
        run_id=run_id,
        stage=stage,
        message=message,
        data=dict(data) if data else {},
    )


class ProgressSink(Protocol):
    def emit(self, event: ProgressEvent) -> None: ...


class NullSink:
    def emit(self, event: ProgressEvent) -> None:
        return


class JsonlSink:
    """Append-only JSONL writer (thread-safe)."""

    def __init__(self, path: str | Path, *, truncate: bool = False) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        if truncate:
            self.path.write_text("", encoding="utf-8")

    def emit(self, event: ProgressEvent) -> None:
        line = json.dumps(event.to_dict(), ensure_ascii=False)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")


class QueueSink:
    """In-process queue for live TUI consumers."""

    def __init__(self, maxsize: int = 0) -> None:
        self.queue: queue.Queue[ProgressEvent] = queue.Queue(maxsize=maxsize)

    def emit(self, event: ProgressEvent) -> None:
        try:
            self.queue.put_nowait(event)
        except queue.Full:
            try:
                self.queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self.queue.put_nowait(event)
            except queue.Full:
                pass


class FanoutSink:
    def __init__(self, sinks: list[ProgressSink] | None = None) -> None:
        self.sinks = list(sinks or [])

    def add(self, sink: ProgressSink) -> None:
        self.sinks.append(sink)

    def emit(self, event: ProgressEvent) -> None:
        for sink in self.sinks:
            try:
                sink.emit(event)
            except Exception:
                continue


def emit_safe(sink: ProgressSink | None, event: ProgressEvent) -> None:
    """Best-effort emit: observation must never abort the pipeline."""
    if sink is None:
        return
    try:
        sink.emit(event)
    except Exception:
        return
