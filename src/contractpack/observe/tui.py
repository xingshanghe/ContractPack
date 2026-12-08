"""Textual observation UI (optional dependency: textual)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable

from contractpack.observe.events import ProgressEvent, QueueSink

STAGES = ("S0", "S1", "S2", "S3", "S4", "S5", "S6")


def textual_available() -> bool:
    try:
        import textual  # noqa: F401

        return True
    except ImportError:
        return False


def require_textual() -> None:
    if not textual_available():
        raise SystemExit(
            "Textual is required for observe UI.\n"
            "Install with: pip install 'contractpack[observe]'"
        )


def _stage_label(done: set[str], current: str | None) -> str:
    parts: list[str] = []
    for s in STAGES:
        if s in done:
            parts.append(f"[green]{s}✓[/]")
        elif s == current:
            parts.append(f"[yellow]{s}…[/]")
        else:
            parts.append(f"[dim]{s}[/]")
    return " → ".join(parts)


def build_observe_app():
    """Import Textual lazily and return ObserveApp class."""
    require_textual()

    from textual.app import App, ComposeResult
    from textual.containers import Horizontal, Vertical
    from textual.reactive import reactive
    from textual.widgets import Footer, Header, RichLog, Static

    class ObserveApp(App[int]):
        """Live run / watch progress for ContractPack jobs."""

        CSS = """
        Screen { layout: vertical; }
        #status { height: 3; padding: 0 1; }
        #stages { height: 3; padding: 0 1; }
        #body { height: 1fr; }
        #log { width: 3fr; border: solid $accent; }
        #side { width: 2fr; border: solid $primary; padding: 0 1; }
        #result { height: 5; padding: 0 1; border-top: solid $surface; }
        """

        BINDINGS = [
            ("q", "quit", "Quit"),
            ("c", "clear_log", "Clear log"),
        ]

        status_line: reactive[str] = reactive("idle")
        stages_line: reactive[str] = reactive(_stage_label(set(), None))
        side_text: reactive[str] = reactive("counts: —")
        result_line: reactive[str] = reactive("result: —")

        def __init__(
            self,
            *,
            queue_sink: QueueSink,
            worker: Callable[[], None] | None = None,
            watch_path: Path | None = None,
            title_source: str = "",
        ) -> None:
            super().__init__()
            self.queue_sink = queue_sink
            self.worker = worker
            self.watch_path = watch_path
            self.title_source = title_source
            self._done_stages: set[str] = set()
            self._current_stage: str | None = None
            self._counts: dict[str, Any] = {}
            self._model_stats = {"started": 0, "finished": 0, "accepted": 0, "error": 0}
            self._last_model = "—"
            self._exit_code = 0
            self._run_completed = False
            self._worker_thread: threading.Thread | None = None
            self._watch_thread: threading.Thread | None = None
            self._stop = threading.Event()

        def compose(self) -> ComposeResult:
            yield Header(show_clock=True)
            yield Static(id="status")
            yield Static(id="stages")
            with Horizontal(id="body"):
                yield RichLog(id="log", markup=True, highlight=True, wrap=True)
                yield Static(id="side")
            yield Static(id="result")
            yield Footer()

        def on_mount(self) -> None:
            self.title = f"ContractPack Observe — {self.title_source or 'job'}"
            self.set_interval(0.15, self._drain_queue)
            self.query_one("#status", Static).update(self.status_line)
            self.query_one("#stages", Static).update(self.stages_line)
            self.query_one("#side", Static).update(self.side_text)
            self.query_one("#result", Static).update(self.result_line)
            if self.worker is not None:
                self._worker_thread = threading.Thread(target=self._run_worker, daemon=True)
                self._worker_thread.start()
            if self.watch_path is not None:
                self._watch_thread = threading.Thread(target=self._tail_file, daemon=True)
                self._watch_thread.start()

        def _run_worker(self) -> None:
            assert self.worker is not None
            try:
                self.worker()
            except Exception:
                # run_to_dir already emits run_failed onto the shared sink.
                self._exit_code = 1

        def _tail_file(self) -> None:
            path = self.watch_path
            assert path is not None
            pos = 0
            if path.is_file():
                # Start from beginning so watch can replay a finished run.
                pos = 0
            while not self._stop.is_set():
                try:
                    if not path.is_file():
                        time.sleep(0.2)
                        continue
                    with path.open("r", encoding="utf-8") as fh:
                        fh.seek(pos)
                        for line in fh:
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                payload = json.loads(line)
                            except json.JSONDecodeError:
                                continue
                            known = {"type", "ts", "run_id", "stage", "message", "data"}
                            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
                            flat = {k: v for k, v in payload.items() if k not in known}
                            if flat:
                                data = {**data, **flat}
                            ev = ProgressEvent(
                                type=str(payload.get("type") or "unknown"),
                                ts=str(payload.get("ts") or ""),
                                run_id=payload.get("run_id"),
                                stage=payload.get("stage"),
                                message=payload.get("message"),
                                data=data,
                            )
                            self.queue_sink.emit(ev)
                        pos = fh.tell()
                except OSError:
                    pass
                time.sleep(0.2)

        def _drain_queue(self) -> None:
            from queue import Empty

            log = self.query_one("#log", RichLog)
            while True:
                try:
                    ev = self.queue_sink.queue.get_nowait()
                except Empty:
                    break
                self._apply_event(ev, log)

        def _apply_event(self, ev: ProgressEvent, log: RichLog) -> None:
            data = ev.data or {}
            ts = (ev.ts or "")[-12:]
            if ev.type == "run_started":
                self.status_line = f"[cyan]running[/]  source={data.get('source', self.title_source)}"
                log.write(f"{ts} [bold]run_started[/] models={data.get('models')}")
            elif ev.type == "run_finished":
                if self._run_completed and self.result_line.startswith("[green]"):
                    return
                self._run_completed = True
                self.status_line = "[green]finished[/]"
                self.result_line = (
                    f"[green]ok[/] package_id={data.get('package_id')}  "
                    f"tier={data.get('tier')}  clauses={data.get('clauses')}  "
                    f"slots={data.get('slots')}  relations={data.get('relations')}  "
                    f"units={data.get('units')}"
                )
                self._refresh_counts(data)
                log.write(f"{ts} [bold green]run_finished[/] {data.get('package_id')}")
                if self.worker is not None:
                    self.set_timer(0.4, lambda: self.exit(self._exit_code))
            elif ev.type == "run_failed":
                if self._run_completed and self.result_line.startswith("[red]"):
                    return
                self._run_completed = True
                self.status_line = "[red]failed[/]"
                self.result_line = f"[red]error[/] {data.get('error') or ev.message}"
                self._exit_code = 1
                log.write(f"{ts} [bold red]run_failed[/] {data.get('error') or ev.message}")
                if self.worker is not None:
                    self.set_timer(0.4, lambda: self.exit(self._exit_code))
            elif ev.type == "stage_started":
                self._current_stage = ev.stage
                self.stages_line = _stage_label(self._done_stages, self._current_stage)
                self.status_line = f"[yellow]stage {ev.stage}[/]"
                log.write(f"{ts} stage_started {ev.stage}")
            elif ev.type == "stage_finished":
                if ev.stage:
                    self._done_stages.add(ev.stage)
                self._current_stage = None
                self.stages_line = _stage_label(self._done_stages, None)
                self._refresh_counts(data)
                log.write(f"{ts} stage_finished {ev.stage} {data}")
            elif ev.type == "counts":
                self._refresh_counts(data)
            elif ev.type == "model_started":
                self._model_stats["started"] += 1
                self._last_model = str(data.get("model") or data.get("alias") or "—")
                self._refresh_side()
                log.write(
                    f"{ts} [dim]model_started[/] {data.get('task')} "
                    f"{data.get('alias')} {data.get('model')} unit={data.get('unit_id')}"
                )
            elif ev.type == "model_finished":
                self._model_stats["finished"] += 1
                status = str(data.get("status") or "")
                if status == "accepted":
                    self._model_stats["accepted"] += 1
                elif status in {"error", "abstained"}:
                    self._model_stats["error"] += 1
                self._last_model = str(data.get("model") or data.get("alias") or self._last_model)
                self._refresh_side()
                color = "green" if status == "accepted" else "red" if status == "error" else "yellow"
                log.write(
                    f"{ts} [{color}]model_finished[/] {data.get('task')} "
                    f"status={status} tok={data.get('tokens_in')}/{data.get('tokens_out')}"
                )
            else:
                log.write(f"{ts} {ev.type} {data or ev.message or ''}")

            self.query_one("#status", Static).update(self.status_line)
            self.query_one("#stages", Static).update(self.stages_line)
            self.query_one("#side", Static).update(self.side_text)
            self.query_one("#result", Static).update(self.result_line)

        def _refresh_counts(self, data: dict[str, Any]) -> None:
            for k in ("pages", "blocks", "clauses", "tables", "slots", "relations", "units"):
                if k in data:
                    self._counts[k] = data[k]
            self._refresh_side()

        def _refresh_side(self) -> None:
            c = self._counts
            m = self._model_stats
            lines = [
                "[bold]counts[/]",
                f"pages={c.get('pages', '—')}  blocks={c.get('blocks', '—')}",
                f"clauses={c.get('clauses', '—')}  tables={c.get('tables', '—')}",
                f"slots={c.get('slots', '—')}  relations={c.get('relations', '—')}",
                f"units={c.get('units', '—')}",
                "",
                "[bold]models[/]",
                f"last={self._last_model}",
                f"started={m['started']} finished={m['finished']}",
                f"accepted={m['accepted']} err/abstain={m['error']}",
            ]
            self.side_text = "\n".join(lines)

        def action_clear_log(self) -> None:
            self.query_one("#log", RichLog).clear()

        def action_quit(self) -> None:
            self._stop.set()
            code = self._exit_code if self._run_completed else (self._exit_code or 130)
            self.exit(code)

        def on_unmount(self) -> None:
            self._stop.set()

    return ObserveApp


def run_observe_job(
    *,
    worker: Callable[[QueueSink], None],
    title_source: str = "",
) -> int:
    """Run ``worker(queue_sink)`` in a background thread while showing the TUI."""
    ObserveApp = build_observe_app()
    sink = QueueSink()

    def _wrapped() -> None:
        worker(sink)

    app = ObserveApp(queue_sink=sink, worker=_wrapped, title_source=title_source)
    result = app.run()
    return int(result or 0)


def run_observe_watch(out_dir: str | Path) -> int:
    ObserveApp = build_observe_app()
    out = Path(out_dir)
    events = out / "trace" / "events.jsonl"
    sink = QueueSink()
    app = ObserveApp(
        queue_sink=sink,
        watch_path=events,
        title_source=str(out),
    )
    # Only synthesize finish if events.jsonl is missing (JSONL is source of truth).
    pkg_path = out / "contract-package.json"
    if pkg_path.is_file() and not events.is_file():
        try:
            pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
            sink.emit(
                ProgressEvent(
                    type="run_finished",
                    run_id=(pkg.get("run") or {}).get("run_id"),
                    data={
                        "package_id": pkg.get("package_id"),
                        "tier": (pkg.get("document") or {}).get("quality", {}).get("tier"),
                        "pages": (pkg.get("document") or {}).get("pages"),
                        "blocks": len(pkg.get("blocks") or []),
                        "clauses": len(pkg.get("clauses") or []),
                        "slots": len(pkg.get("slots") or []),
                        "relations": len(pkg.get("relations") or []),
                        "units": len(pkg.get("units") or []),
                    },
                )
            )
        except (OSError, json.JSONDecodeError):
            pass
    result = app.run()
    return int(result or 0)
