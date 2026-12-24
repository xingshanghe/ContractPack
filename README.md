# ContractPack

[English](README.md) | [中文](README.zh-CN.md)

Structure-first, evidence-anchored parsing engine for large contracts.

**Status: 0.1.0** — P0 + W1–W4 core path is runnable (S0–S6 rules-first + multi-format
parse + pluggable OCR + trace/replay + OpenAI-compat adapter + agent tools / optional MCP).
Optional OCR extras; legacy `.doc` works without LibreOffice (OLE fallback).
Still missing: llama.cpp in-process, HTTP package API. See `docs/工程化设计-v1.0.md`.

## Scope

ContractPack only parses. It turns a contract into a **Contract Package**: structured,
addressable, replayable data. It does **not** review, score, compare, or draft.

See [`SCOPE.md`](SCOPE.md) for the frozen In/Out boundary.

Deliverable: `Contract Package` (`cp/1.0`) with blocks, page map, ledger, clauses,
tables, slots, relations, units.

## Documentation

| Doc | What it covers |
|---|---|
| **[`docs/使用说明.md`](docs/使用说明.md)** | Feature overview & operator guide (start here; Chinese) |
| [`docs/README.md`](docs/README.md) | Full docs index |
| [`docs/contracts/llm-tools.md`](docs/contracts/llm-tools.md) | OpenAI function-calling + MCP tool surface |
| [`docs/contracts/observe-surface.md`](docs/contracts/observe-surface.md) | Observe UI ↔ HTTP ↔ CLI ↔ Python |
| [`docs/contracts/agent-consumer-guide.md`](docs/contracts/agent-consumer-guide.md) | How downstream agents consume a Package |
| [`docs/architecture/README.md`](docs/architecture/README.md) | Interactive architecture diagrams |
| [`SCOPE.md`](SCOPE.md) | Product boundary |

## Install

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
contractpack --version
```

| Extra | Install | Enables |
|---|---|---|
| OCR (Tesseract) | `pip install -e ".[ocr]"` | Scan PDF / images |
| OCR (Paddle) | `pip install -e ".[ocr-paddle]"` | PaddleOCR (bring your own paddlepaddle) |
| Observe TUI | `pip install -e ".[observe]"` | Textual terminal UI |
| MCP | `pip install -e ".[mcp]"` | `contractpack mcp serve` for Cursor / Claude |

`pip` install does **not** require LibreOffice. For legacy `.doc`:

1. If `soffice` is on `PATH` (optional on servers/Docker) → convert to DOCX then parse (better quality)
2. Otherwise silent OLE text fallback → package marked `doc_ole_fallback` (no user-facing error)

Default Docker image is Alpine and does not include LibreOffice (smaller image).
Legacy `.doc` uses OLE text fallback. Optional LibreOffice conversion remains a host/package extra.

```bash
docker build -t contractpack .
docker run --rm -v "$PWD:/data" contractpack \
  run /data/contract.doc --out /data/out --no-model
```

Server deploy on `192.168.2.165` (API `11001`, UI `11002`, configs mapped):

```bash
make deploy
```

Or on Debian/Ubuntu hosts: `apt install libreoffice-writer-nogui`.

## Quick start

```bash
# Local layout (recommended)
#   workspace/input/   — source documents
#   workspace/output/  — all run / dashboard artifacts
make workspace-init
make dashboard          # http://127.0.0.1:8765/dashboard.html

# Parse + package (rules-first; --no-model forces rules-only)
contractpack run workspace/input/sample.docx --out workspace/output/sample --units
contractpack run workspace/input/sample.docx --out workspace/output/sample_rules --no-model --units
contractpack verify workspace/output/sample
```

Full command reference, Dashboard, Profile “rules-only”, and agent tools:
[`docs/使用说明.md`](docs/使用说明.md).

## CLI cheat sheet

```bash
contractpack route PATH --explain
contractpack run PATH --out DIR --units          # optional: --no-model / --profile NAME
contractpack verify DIR
contractpack config validate | show --effective --redact
contractpack models list | ping
contractpack cache stats
contractpack trace DIR --clause KEY
contractpack fields DIR [--field 合同名称] [--q …]
contractpack replay DIR --mode cache|rerun [--source PATH --out DIR]

contractpack observe ui --out DIR --port 8765 --open
contractpack observe search DIR -q 付款
contractpack observe locate DIR --exact 付款 --prefix 关于
contractpack observe export-llm DIR -o /tmp/ctx.md

# Agent tools (OpenAI-compatible; core install)
contractpack tools schemas
contractpack tools call search_contract --out DIR --args '{"q":"付款"}'

# MCP (requires contractpack[mcp])
contractpack mcp serve --out DIR
```

Local Ollama / qwen profiles:

```bash
contractpack --profile ollama models ping
contractpack --profile ollama run workspace/input/sample.docx --out workspace/output/ollama --units
contractpack --profile qwen run workspace/input/sample.docx --out workspace/output/qwen --units
```

Parity matrix (UI ↔ HTTP ↔ CLI ↔ Python): [`docs/contracts/observe-surface.md`](docs/contracts/observe-surface.md).  
Agent tools detail: [`docs/contracts/llm-tools.md`](docs/contracts/llm-tools.md).

## Library

```python
from contractpack import Engine

eng = Engine.from_config(no_model=True)  # S0–S2, no model calls
doc = eng.parse("contract.docx")
pkg = eng.package(doc)
eng.verify(pkg)
```

```python
from contractpack.tools import ToolSession, as_openai_tools, invoke

session = ToolSession(out_root="workspace/output", no_model=True)
tools = as_openai_tools()
payload, session = invoke("search_contract", {"q": "付款"}, session)
```

## Layout

```
SCOPE.md
schemas/package.schema.json
src/contractpack/
  engine.py          Engine facade
  s0_ingest.py       Preflight + content hash
  s1_route.py        Probe + RoutePlan
  s2_parse/          DOCX / PDF / plain / HTML / RTF / OCR
  package_builder.py Contract Package skeleton
  hashing.py         JCS-style canonical hash / IDs
  observe/           Progress events + dashboard + facade
  tools/             Agent handlers + OpenAI / MCP adapters
  tasks/             TaskRegistry
tests/
  fixtures/          sample.docx, sample_text.pdf
docs/
  使用说明.md         User guide (Chinese)
  README.md          Docs index
  contracts/         Observe / LLM tools / agent consumer contracts
  architecture/      Interactive architecture diagrams
  examples/          Sample contracts + trial notes
```

## What 0.1.0 does / does not

| Does | Does not |
|---|---|
| DOCX + text PDF → blocks + page status | Encrypted PDF decrypt |
| TXT / MD / HTML / RTF / OFD native parse | llama.cpp in-process adapter |
| Scan PDF / image via Paddle/Tesseract or stub | Calibrated confidence thresholds |
| Legacy `.doc` (LO convert if present, else OLE fallback) | Review / compare / opinions |
| RoutePlan + quality tier A/B/C | Public HTTP package API |
| S3–S6 (rules-first; optional model escalate) | Live T4–T8 model packs as product features |
| Trace + replay (cache/rerun) + artifacts | — |
| OpenAI-compat adapter (vLLM/SGLang/Ollama) | — |
| Observe dashboard + offline/session CLI | — |
| Agent tools: OpenAI schemas + optional MCP | — |

## Development

```bash
pytest
ruff check src tests
```

## License

Apache-2.0. See `LICENSE`.
