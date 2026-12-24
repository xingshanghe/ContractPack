# Changelog

## 0.1.0 (+ multi-format ingest)

First functional release: P0 + W1–W4 pipeline (S0–S6 rules-first).

### Added

- Upstream locate API (`cp.location/1.0`): hard + soft anchors, clickable `citation` chips,
  Python / HTTP `/api/locate` / CLI `observe locate` / tool `locate_anchor`.
  Hits return start/end for page, char, extracted-block line, and block_id so a
  fragment can be rendered as a range.

- Progress observation: `out/trace/events.jsonl` on every `run` (stages / model / counts);
  local web replay UI `contractpack observe ui --out DIR` (stdlib HTTP flame timeline);
  optional Textual TUI via `pip install 'contractpack[observe]'` and
  `contractpack observe run|watch` (model-agnostic)
- Qwen local profile: `contractpack.qwen.toml` (`qwen3:4b` over Ollama)
- Config + FakeGateway + TaskExecutor + cache/telemetry
- **S3** structure, **S4** slots/`norm_ops`, **S5** relations
- **S6** units with `closure_status` / `dropped_refs` / `self_contained`
- Multi-format S2: TXT / MD / HTML / RTF / OFD; legacy `.doc` with optional
  LibreOffice convert + silent OLE fallback (`doc_ole_fallback`)
- Dockerfile: slim Alpine runtime (no LibreOffice) for server deploy; `.doc` uses OLE fallback
- Pluggable OCR (`route.ocr_engine=auto|paddle|tesseract|none`); extras `[ocr]`,
  `[ocr-paddle]`; `auto` prefers Paddle then Tesseract then stub
- Trace (`clause → spans → blocks`) + replay (`cache` / `rerun`) + stage/page artifacts
- OpenAI-compatible model adapter (optional; Fake remains default)
- Ollama profile (`contractpack.ollama.toml`) + resilient JSON extraction (fences/thinking)
- T2 batching (`TaskExecutor.run_many`) + numbering strong-signal skip + sqlite cache profile
- W1 baseline hashes preserved when stages are limited to S0–S2
- `SCOPE.md` boundary freeze (In/Out, grey zone, overstep signals).
- `schemas/package.schema.json` (`cp/1.0`) including `page.status`, `cells`, `norm_ops`,
  `closure_status`, ContractSet hooks.
- Content-addressable IDs / JCS-style hashing (`doc_id`, `package_id`, `page_id`, cache key).
- Reason codes (`errors.py`) and `TaskRegistry` whitelist (no model calls yet).
- Engine + CLI: `run`, `route --explain`, `verify`.
- Parsers: DOCX (python-docx), text-layer PDF (pypdf) with `ok|partial|failed` pages.
- Boundary CI tests (schema field blacklist, task whitelist, prompt keyword scan).
- Fixtures: `tests/fixtures/sample.docx`, `sample_text.pdf`.

### Non-goals (explicit)

- No HTTP service, review/compare, llama.cpp in-process,
  stage-selective checkpoint resume (`--from` beyond S0), confidence calibration,
  or ContractSet cross-doc resolution.

## 0.0.1

- Initial scaffold: package layout, CLI shape, tests, Apache-2.0 license.
- Name reservation placeholder; no functional parsing yet.
