# 示例合同试跑

完整功能与操作说明见 [`../使用说明.md`](../使用说明.md)；Agent 工具见 [`../contracts/llm-tools.md`](../contracts/llm-tools.md)。

样例文件：

- `自愿性认证合同汇编（示范文本）.docx`
- `自愿性认证合同汇编（示范文本）.pdf`（53 页，有文本层）

## 观测（与模型无关）

每次 `run` 都会写 `out/trace/events.jsonl`（阶段 / 模型调用 / 计数 / 结束）。

**推荐：本地网页回放（火焰时间线，stdlib HTTP，无额外依赖）**

本地目录约定：`workspace/input/`（输入）+ `workspace/output/<job>/`（产物）。也可：`make workspace-init && make dashboard`。

```bash
make workspace-init
contractpack observe ui --out workspace/output/dashboard --port 8765 --open
# 浏览器打开 http://127.0.0.1:8765/dashboard.html
# 页面含：选文件 Pack · 模型齿轮 · 火焰回放 · 条款/槽位/单元 · LLM I/O · Export LLM
# 说明：旧产物若无 trace/prompts，需重新 Pack/run 一次才会落盘模型 I/O
```

可选 Textual 终端面板：

```bash
pip install 'contractpack[observe]'
contractpack --profile qwen observe run "workspace/input/自愿性认证合同汇编（示范文本）.docx" \
  --out workspace/output/qwen_docx --units
contractpack observe watch workspace/output/qwen_docx
```

纯事件流：

```bash
tail -f workspace/output/qwen_docx/trace/events.jsonl
```

## qwen3:4b 试跑（2026-12-08）

前置：`ollama serve` 且已拉取 `qwen3:4b`。

```bash
make workspace-init
contractpack --profile qwen models ping
contractpack --profile qwen run "workspace/input/自愿性认证合同汇编（示范文本）.docx" --out workspace/output/qwen_docx --units
contractpack --profile qwen run "workspace/input/自愿性认证合同汇编（示范文本）.pdf" --out workspace/output/qwen_pdf --units
contractpack verify workspace/output/qwen_docx
contractpack verify workspace/output/qwen_pdf
```

### 结果摘要

| 输入 | verify | pages | clauses | slots | relations | units | model_runs | verify |
|---|---|---:|---:|---:|---:|---:|---:|---|
| DOCX | A | 1 | 59 | 338 | 62 | 59 | 25×`qwen3:4b`（均 abstained，规则兜底） | ok |
| PDF | A | 53 | 296 | 344 | 60 | 296 | 0（本趟未触发模型任务） | ok |

说明：

- **包契约正确**：两份均通过 `verify`（schema + `package_hash`）。
- **DOCX vs PDF 条款数差大**：PDF 按页切块更碎，结构器挂出更多条款节点；比对应对齐同一格式或先做跨格式归一，不宜直接按条数等同。
- **qwen3:4b 调用多为 abstained**：小模型 JSON 约束仍不稳；流水线按设计回退规则，产物仍可用。观测事件里能看到 `model_started` / `model_finished`。
- 产物目录默认 gitignore（`workspace/output/**`、遗留 `out_*/`），不入库。
