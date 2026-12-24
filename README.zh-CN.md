# ContractPack

[English](README.md) | [中文](README.zh-CN.md)

面向大型合同的结构优先、证据锚定解析引擎。

**状态：0.1.0** — P0 + W1–W4 核心路径可跑（S0–S6 规则优先 + 多格式解析 + 可插拔 OCR +
溯源/回放 + OpenAI 兼容适配器 + Agent 工具 / 可选 MCP）。
OCR 为可选依赖；老 `.doc` 无需 LibreOffice（OLE 兜底）。
尚未完成：llama.cpp 进程内适配、HTTP Package API。详见 `docs/工程化设计-v1.0.md`。

## 产品边界

ContractPack **只做解析**。它把合同变成 **Contract Package**：结构化、可定位、可回放的数据。
它**不**审阅、不打分、不比对、不起草。

冻结的 In/Out 边界见 [`SCOPE.md`](SCOPE.md)。

交付物：`Contract Package`（`cp/1.0`），含 blocks、page map、ledger、clauses、
tables、slots、relations、units。

## 文档

| 文档 | 内容 |
|---|---|
| **[`docs/使用说明.md`](docs/使用说明.md)** | **功能总览与操作指南（推荐先读）** |
| [`docs/README.md`](docs/README.md) | 全部文档索引 |
| [`docs/contracts/llm-tools.md`](docs/contracts/llm-tools.md) | OpenAI function-calling + MCP 工具面 |
| [`docs/contracts/observe-surface.md`](docs/contracts/observe-surface.md) | Observe UI ↔ HTTP ↔ CLI ↔ Python |
| [`docs/contracts/agent-consumer-guide.md`](docs/contracts/agent-consumer-guide.md) | 下游智能体如何消费 Package |
| [`docs/architecture/README.md`](docs/architecture/README.md) | 交互式架构图 |
| [`SCOPE.md`](SCOPE.md) | 产品边界 |

## 安装

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
contractpack --version
```

| 可选组件 | 安装命令 | 能力 |
|---|---|---|
| OCR（Tesseract） | `pip install -e ".[ocr]"` | 扫描 PDF / 图片 |
| OCR（Paddle） | `pip install -e ".[ocr-paddle]"` | PaddleOCR（需自备 paddlepaddle） |
| Observe TUI | `pip install -e ".[observe]"` | Textual 终端 UI |
| MCP | `pip install -e ".[mcp]"` | `contractpack mcp serve`，供 Cursor / Claude 使用 |

`pip` 安装**不依赖** LibreOffice。老 `.doc` 时：

1. 若环境有 `soffice`（服务端/Docker 可选预装）→ 转 DOCX 再解析（质量更好）
2. 否则静默 OLE 文本兜底 → 包内标记 `doc_ole_fallback`（用户无感、不报错）

默认 Docker 镜像基于 Alpine，不预装 LibreOffice，以减小体积。
老 `.doc` 走内置 OLE 文本兜底。需要完整转换时，可在宿主机安装 LibreOffice。

```bash
docker build -t contractpack .
docker run --rm -v "$PWD:/data" contractpack \
  run /data/合同.doc --out /data/out --no-model
```

部署到 `192.168.2.165`（服务端口 `11001`，UI 端口 `11002`，配置目录映射到宿主机）：

```bash
make deploy
```

或在 Debian/Ubuntu 主机：`apt install libreoffice-writer-nogui`。

## 快速开始

```bash
# 推荐本地目录布局
#   workspace/input/   — 源文档
#   workspace/output/  — 全部 run / Dashboard 产物
make workspace-init
make dashboard          # http://127.0.0.1:8765/dashboard.html

# 解析 + 打包（规则优先；--no-model 强制仅规则）
contractpack run workspace/input/sample.docx --out workspace/output/sample --units
contractpack run workspace/input/sample.docx --out workspace/output/sample_rules --no-model --units
contractpack verify workspace/output/sample
```

完整命令说明、Dashboard、Profile「强制仅规则」、Agent 工具等见
[`docs/使用说明.md`](docs/使用说明.md)。

## CLI 速查

```bash
contractpack route PATH --explain
contractpack run PATH --out DIR --units          # 可选：--no-model / --profile NAME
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

# Agent 工具（OpenAI 兼容；核心安装即可）
contractpack tools schemas
contractpack tools call search_contract --out DIR --args '{"q":"付款"}'

# MCP（需 contractpack[mcp]）
contractpack mcp serve --out DIR
```

本地 Ollama / qwen profile：

```bash
contractpack --profile ollama models ping
contractpack --profile ollama run workspace/input/sample.docx --out workspace/output/ollama --units
contractpack --profile qwen run workspace/input/sample.docx --out workspace/output/qwen --units
```

能力对等矩阵（UI ↔ HTTP ↔ CLI ↔ Python）：[`docs/contracts/observe-surface.md`](docs/contracts/observe-surface.md)。  
Agent 工具细节：[`docs/contracts/llm-tools.md`](docs/contracts/llm-tools.md)。

## 作为库使用

```python
from contractpack import Engine

eng = Engine.from_config(no_model=True)  # S0–S2，不调用模型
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

## 目录结构

```
SCOPE.md
schemas/package.schema.json
src/contractpack/
  engine.py          Engine 门面
  s0_ingest.py       预检 + 内容哈希
  s1_route.py        Probe + RoutePlan
  s2_parse/          DOCX / PDF / 纯文本 / HTML / RTF / OCR
  package_builder.py Contract Package 骨架
  hashing.py         JCS 风格规范哈希 / ID
  observe/           进度事件 + Dashboard + facade
  tools/             Agent handlers + OpenAI / MCP 适配
  tasks/             TaskRegistry
tests/
  fixtures/          sample.docx, sample_text.pdf
docs/
  使用说明.md         使用指南（中文）
  README.md          文档索引
  contracts/         Observe / LLM 工具 / Agent 消费契约
  architecture/      交互式架构图
  examples/          样例合同 + 试用笔记
```

## 0.1.0 已做 / 未做

| 已做 | 未做 |
|---|---|
| DOCX + 文本 PDF → blocks + page status | 加密 PDF 解密 |
| TXT / MD / HTML / RTF / OFD 原生解析 | llama.cpp 进程内适配器 |
| 扫描 PDF / 图片经 Paddle/Tesseract 或 stub | 校准后的置信度阈值 |
| 老 `.doc`（有 LO 则转换，否则 OLE 兜底） | 审阅 / 比对 / 意见 |
| RoutePlan + 质量分档 A/B/C | 公开 HTTP Package API |
| S3–S6（规则优先；可选模型升级） | 将 T4–T8 模型包作为产品功能上线 |
| Trace + replay（cache/rerun）+ artifacts | — |
| OpenAI 兼容适配器（vLLM/SGLang/Ollama） | — |
| Observe Dashboard + 离线/会话 CLI | — |
| Agent 工具：OpenAI schemas + 可选 MCP | — |

## 开发

```bash
pytest
ruff check src tests
```

## 许可证

Apache-2.0。见 `LICENSE`。
