# ContractPack 文档

从这里进入全部说明与设计稿。

## 使用者

| 文档 | 说明 |
|---|---|
| [使用说明.md](./使用说明.md) | **功能总览与操作指南**（推荐先读） |
| [../README.md](../README.md) | 仓库入口：安装、快速命令、状态 |
| [../SCOPE.md](../SCOPE.md) | 产品边界（只解析，不审阅） |
| [examples/README.md](./examples/README.md) | 样例合同与试跑笔记 |

## Agent / 集成

| 文档 | 说明 |
|---|---|
| [contracts/llm-tools.md](./contracts/llm-tools.md) | OpenAI function-calling + MCP 工具面 |
| [contracts/observe-surface.md](./contracts/observe-surface.md) | Observe UI ↔ HTTP ↔ CLI ↔ Python |
| [contracts/agent-consumer-guide.md](./contracts/agent-consumer-guide.md) | 下游智能体如何消费 Contract Package |
| [contracts/anchors.md](./contracts/anchors.md) | 文件坐标系锚定 / TextQuote / locate_anchor |
| [contracts/ids-and-hashing.md](./contracts/ids-and-hashing.md) | ID 与哈希契约 |

## 设计与架构

| 文档 | 说明 |
|---|---|
| [architecture/README.md](./architecture/README.md) | 交互式架构图（系统 / 流水线 / 包数据流） |
| [工程化设计-v1.0.md](./工程化设计-v1.0.md) | 工程化方案与完成度盘点 |
| [合同解析引擎-精简设计-v3.0.md](./合同解析引擎-精简设计-v3.0.md) | 引擎架构与契约 |
| [小模型解析大文件-详细设计-v1.0.md](./小模型解析大文件-详细设计-v1.0.md) | 小模型协议 |
| [边界锁定与设计核对-v1.0.md](./边界锁定与设计核对-v1.0.md) | 边界核对 |
| [检索与多视角投影-设计附录-v0.1.md](./检索与多视角投影-设计附录-v0.1.md) | 检索附录 |

产品 / 采购类文稿与归档设计见同目录下其它 `*.md` 与 `archive/`。
