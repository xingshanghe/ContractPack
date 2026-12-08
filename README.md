# ContractPack

Structure-first, evidence-anchored parsing engine for large contracts.

**Status: 0.1.0** — P0 + W1–W4 core path runnable (S0–S6 rules-first + multi-format
parse + pluggable OCR + trace/replay + OpenAI-compat adapter). Optional OCR extras;
legacy `.doc` works without LibreOffice (OLE fallback). Still missing: llama.cpp
in-process, HTTP API. See `docs/工程化设计-v1.0.md`.

## Scope

ContractPack only parses. It turns a contract into a **Contract Package**: structured,
addressable, replayable data. It does **not** review, score, compare, or draft.

See [`SCOPE.md`](SCOPE.md) for the frozen In/Out boundary.

Deliverable: `Contract Package` (`cp/1.0`) with blocks, page map, ledger, and (later)
clause trees, tables, slots, relations, units.

## Install

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
contractpack --version
```

`pip` 安装**不依赖** LibreOffice。老 `.doc` 时：

1. 若环境有 `soffice`（服务端/Docker 可选预装）→ 转 DOCX 再解析（质量更好）
2. 否则静默 OLE 文本兜底 → 包内标记 `doc_ole_fallback`（用户无感、不报错）

可选 OCR：

```bash
pip install -e ".[ocr]"          # Tesseract + Pillow + pypdfium2
pip install -e ".[ocr-paddle]"   # PaddleOCR（需自备 paddlepaddle）
```

服务端完整 `.doc` 转换（镜像预装 LibreOffice，库仍用 pip）：

```bash
docker build -t contractpack .
docker run --rm -v "$PWD:/data" contractpack \
  run /data/合同.doc --out /data/out --no-model
```

或在 Debian/Ubuntu 主机：`apt install libreoffice-writer-nogui`。

## CLI

```bash
# Route plan (deterministic)
contractpack route tests/fixtures/sample.docx --explain

# Local layout (recommended)
#   workspace/input/   — source documents
#   workspace/output/  — all run / dashboard artifacts
make workspace-init
make dashboard          # http://127.0.0.1:8765/dashboard.html

# Parse + package (S0–S6 by default; --no-model keeps Fake/LLM off)
contractpack run workspace/input/sample.docx --out workspace/output/sample --no-model --units
contractpack verify workspace/output/sample

# Config
contractpack config validate
contractpack config show --effective --redact
contractpack models list
contractpack cache stats

# Trace a clause back to spans/blocks
contractpack trace workspace/output/sample --clause "第一条"

# Replay previous run (cache mode verifies stored package hash)
contractpack replay workspace/output/sample --mode cache
# Rerun from source and diff
contractpack replay workspace/output/sample --mode rerun \
  --source workspace/input/sample.docx --out workspace/output/sample_replay

# Local Ollama (requires `ollama serve` + a chat model, e.g. llama3.2)
contractpack --profile ollama models ping
contractpack --profile ollama run workspace/input/sample.docx --out workspace/output/ollama --units
# qwen3:4b profile
contractpack --profile qwen models ping
contractpack --profile qwen run workspace/input/sample.docx --out workspace/output/qwen --units
# Force T2 model calls into the ambiguous heading band:
contractpack --profile ollama \
  --set parse.heading_threshold=0.99 --set parse.heading_ambiguous_low=0.01 \
  run workspace/input/sample.docx --out workspace/output/ollama_t2 --units
CONTRACTPACK_OLLAMA=1 pytest -q tests/test_ollama_live.py

# Observe dashboard (stdlib HTTP) — or: make dashboard
contractpack observe ui --out workspace/output/dashboard --port 8765 --open
# Optional Textual TUI
pip install 'contractpack[observe]'
contractpack --profile qwen observe run workspace/input/*.docx --out workspace/output/qwen_docx --units
# or: tail -f workspace/output/qwen_docx/trace/events.jsonl
```

Optimizations (models path): ambiguous `is_heading` calls are **batched** (`run_many`);
numbering hits skip T2; Ollama profile uses **sqlite** cache under `.contractpack/cache`.
Progress observation is **model-agnostic** (JSONL + optional Textual).

Library:

```python
from contractpack import Engine

eng = Engine.from_config(no_model=True)  # S0–S2, no model calls
doc = eng.parse("contract.docx")
pkg = eng.package(doc)
eng.verify(pkg)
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
  observe/           Progress events + optional Textual TUI
  tasks/             TaskRegistry (register only in 0.1.0)
tests/
  fixtures/          sample.docx, sample_text.pdf
docs/contracts/      ID/hashing rules
docs/examples/       Sample contracts + trial notes
```

## What 0.1.0 does / does not

| Does | Does not |
|---|---|
| DOCX + text PDF → blocks + page status | Encrypted PDF decrypt |
| TXT / MD / HTML / RTF / OFD native parse | llama.cpp in-process adapter |
| Scan PDF / image via Paddle/Tesseract or stub | Calibrated confidence thresholds |
| Legacy `.doc`（有 LO 则转换，否则 OLE 兜底） | Review / compare / opinions |
| RoutePlan + quality tier A/B/C | HTTP package API |
| S3–S6 (rules-first; optional Fake/T2) | Live T4–T8 model packs |
| Trace + replay (cache/rerun) + artifacts | — |
| OpenAI-compat adapter (vLLM/SGLang) | — |

## Development

```bash
pytest
ruff check src tests
```

## License

Apache-2.0. See `LICENSE`.
