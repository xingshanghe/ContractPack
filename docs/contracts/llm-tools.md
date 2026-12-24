# LLM tool surfaces — OpenAI tools + MCP

> 双协议适配层，共用一套 handlers。SCOPE：仅结构事实（what / where / certainty）。  
> 无审阅、打分、起草类工具。使用者操作总览见 [`../使用说明.md`](../使用说明.md)。

## Architecture

```
Agent host (Cursor / Claude / Ollama / OpenAI)
        │
   ┌────┴────┐
   MCP stdio   OpenAI/Ollama tools JSON + dispatch
   └────┬────┘
        ▼
 contractpack.tools.handlers.invoke
        │
        ├── ToolSession (out_root + active_run)
        ├── observe.facade (search / clause / unit / export_llm / locate)
        └── engine.run_to_dir (parse_contract)
```

| Layer | Module | Deps |
|---|---|---|
| Session | `contractpack.tools.session` | core |
| Schemas | `contractpack.tools.schemas` | core |
| Handlers | `contractpack.tools.handlers` | core |
| OpenAI | `contractpack.tools.openai_tools` | core |
| MCP | `contractpack.tools.mcp_server` | optional `[mcp]` |
| CLI | `contractpack tools …` / `contractpack mcp serve` | core (+ `[mcp]` for serve) |

## Tools (whitelist)

| Name | Required params | Optional | Behavior |
|---|---|---|---|
| `parse_contract` | `path` | `profile`, `units` (default true) | 解析文件到 out 下 `YYYY-MM-DD/<stem>/<id>/`；返回 summary 并更新 `active_run` |
| `search_contract` | `q` | `limit` (default 80) | 检索活动包条款/槽位 |
| `get_clause` | `key` | — | 按条款 key 取全文 |
| `get_unit` | `id` | — | 按 unit id 取预算片（含 clause texts） |
| `export_context` | — | `keys`, `unit_ids`, `max_chars` (default 12000) | 导出 markdown 上下文给下游模型 |
| `locate_anchor` | 至少一个 selector | `exact`, `prefix`, `suffix`, `page`, `char`, `clause_key`, `slot_id`, `block_id` | 硬锚+软锚定位；返回 `cp.location/1.0`（`status`=`exact\|ambiguous\|unresolved`，hits 含 `citation`/`hard`/`soft`/`render`；不写回原文件） |

所有工具返回 facade 风格 dict，含 `ok: bool`。失败时含 `error`。  
锚定契约见 [`anchors.md`](./anchors.md)。

## Session binding

- 启动需 `--out ROOT`（不存在则创建）。
- `active_run`：相对 ROOT 的路径（`YYYY-MM-DD/<stem>/<id>/`）。
- 若 `active_run` 为空且存在 `ROOT/contract-package.json`，则用 ROOT。
- 否则依赖包的工具返回：`{ok:false, error:"no active package; call parse_contract first"}`。
- `parse_contract` 的 `path` 必须是已存在的普通文件；run 路径防穿越复用 `resolve_under`。

与 Dashboard「强制仅规则」的关系：

- CLI/MCP `--no-model` → 解析不调模型栈。
- 下游模型**调用**这些工具，是另一条线：消费 Package，不等于解析时升级。

## CLI

```bash
# OpenAI / Ollama-compatible tools JSON（无需安装 mcp）
contractpack tools schemas
contractpack tools session --out workspace/output [--active-run REL]
contractpack tools call TOOL --out ROOT [--active-run REL] [--no-model] \
  --args '{"q":"付款"}'

# MCP stdio
pip install 'contractpack[mcp]'
contractpack mcp serve --out workspace/output [--profile qwen] [--no-model]
```

退出码：`0` 成功；`1` 业务失败（`ok:false`）；`2` 缺依赖 / 参数错误。

### Cursor MCP 配置示例

```json
{
  "mcpServers": {
    "contractpack": {
      "command": "contractpack",
      "args": ["mcp", "serve", "--out", "/absolute/path/to/workspace/output"]
    }
  }
}
```

建议 `command` 指向已激活 venv 的绝对路径，例如  
`/path/to/ContractPack/.venv/bin/contractpack`。

## Python

```python
from contractpack.tools import (
    ToolSession,
    as_openai_tools,
    dispatch_tool_call,
    invoke,
)

session = ToolSession(out_root="workspace/output", no_model=True)
tools = as_openai_tools()  # → chat.completions(tools=…)

payload, session = invoke(
    "parse_contract",
    {"path": "workspace/input/sample.docx"},
    session,
)
# OpenAI tool_call 对象：
payload, session = dispatch_tool_call(
    {"function": {"name": "search_contract", "arguments": '{"q":"付款"}'}},
    session,
)
```

## SCOPE

禁止新增 review / score / draft / risk / finding 等工具或字段。  
下游读 Package / `export_context` 后自行判断。参见：

- [`../../SCOPE.md`](../../SCOPE.md)
- [`agent-consumer-guide.md`](./agent-consumer-guide.md)
- Observe 面对照：[`observe-surface.md`](./observe-surface.md)
