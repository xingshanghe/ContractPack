# ContractPack 架构图（Archify）

交互式 HTML 架构图，对应 v3.0 / 工程化设计中的系统边界、流水线与包数据流。

| 图 | 类型 | 回答的问题 | 打开 |
|---|---|---|---|
| 系统架构 | architecture | 组件、主路径、信任边界 | [contractpack-system.html](./contractpack-system.html) |
| 解析流水线 | workflow | S0–S6 如何推进、失败如何入账 | [contractpack-pipeline.html](./contractpack-pipeline.html) |
| Contract Package 数据流 | dataflow | 原文如何变成可定位事实与交付物 | [contractpack-package.html](./contractpack-package.html) |

## 源文件

- `contractpack-system.architecture.json`
- `contractpack-pipeline.workflow.json`
- `contractpack-package.dataflow.json`

重新生成（需本机已安装 Archify skill）：

```bash
ARCHIFY="$HOME/.cursor/skills/archify/bin/archify.mjs"
ROOT="docs/architecture"
node "$ARCHIFY" deliver architecture "$ROOT/contractpack-system.architecture.json" "$ROOT/contractpack-system.html" --quality showcase
node "$ARCHIFY" deliver workflow "$ROOT/contractpack-pipeline.workflow.json" "$ROOT/contractpack-pipeline.html" --quality showcase
node "$ARCHIFY" deliver dataflow "$ROOT/contractpack-package.dataflow.json" "$ROOT/contractpack-package.html" --quality showcase
```

## 阅读提示

- 浏览器打开 HTML 后可用主题切换、章节 Story、`/` 节点查找、`R` 路径探测、Export 导出 PNG/SVG。
- 图表达的是**设计意图 + 当前模块边界**；实现完成度以 `docs/工程化设计-v1.0.md` §0 盘点为准。
