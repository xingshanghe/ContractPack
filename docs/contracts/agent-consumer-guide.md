# Contract Package —— 下游智能体使用指南

> 给审阅、比对、问答、编排等**下游智能体**看的契约说明。  
> 引擎侧设计原文：`docs/合同解析引擎-精简设计-v3.0.md`、`docs/边界锁定与设计核对-v1.0.md`。  
> Schema：`schemas/package.schema.json`（`package_version = cp/1.0`）。  
> 把 ContractPack **注册成工具**（OpenAI / MCP）：见 [`llm-tools.md`](./llm-tools.md)；操作总览：[`../使用说明.md`](../使用说明.md)。

---

## 0. 三句话结论

1. **输出不是报告**，是一份可校验的结构化 JSON：**Contract Package**（`contract-package.json`）。
2. **审阅 / 比对 / 意见书**不由本引擎产出；下游智能体读包后自己做，并可按事务多轮调度。
3. 引擎内部的“多轮”**只**用于物理续接（表格跨页、条款截断，≤2 轮），**不是**按审查事项一轮轮推进。

---

## 1. 输出长什么样

### 1.1 交付物

| 形态 | 说明 |
|---|---|
| 文件 | 运行产物目录里的 `contract-package.json` |
| 进程内对象 | `Engine.parse()` → `Engine.package()` 返回的 `dict` |
| 资源接口（设计约定） | `package_id` + 同一 schema 的按需展开；见 v3.0 §9 |

三者 **schema 相同**，不是三套契约。

CLI 跑完后 stdout 只给**摘要**（不是包本体）：

```json
{
  "ok": true,
  "package_id": "pkg_...",
  "run_id": "run_...",
  "out": ".../contract-package.json",
  "blocks": 128,
  "pages": 42,
  "tier": "B",
  "clauses": 80,
  "slots": 35,
  "relations": 12,
  "units": 80,
  "models": false
}
```

完整内容在 `out` 指向的 JSON 文件。

### 1.2 包骨架（cp/1.0）

```json
{
  "package_version": "cp/1.0",
  "package_id": "pkg_...",
  "package_hash": "hex64...",
  "run": {
    "run_id": "run_...",
    "input_sha256": "...",
    "pipeline": "0.1.0",
    "route": { "adapter_chain": ["..."], "page_routes": {}, "tier": "B" },
    "versions": { "parser": "...", "structure": "...", "extract": "..." },
    "started_at": "...",
    "finished_at": "..."
  },
  "document": {
    "doc_id": "doc_...",
    "source": "合同.pdf",
    "format": "pdf",
    "pages": 42,
    "quality": { "tier": "B", "text_ratio": 0.42, "ocr_pages": [4, 5], "warnings": [] },
    "page_map": [{ "page": 1, "width": 595, "height": 842, "status": "ok" }]
  },
  "blocks": [],
  "clauses": [],
  "tables": [],
  "slots": [],
  "relations": [],
  "units": [],
  "ledger": {
    "clauses_total": 0,
    "clauses_parsed": 0,
    "low_confidence": 0,
    "failed_pages": [],
    "partial_pages": [],
    "skipped_tables": 0,
    "unresolved_refs": 0
  }
}
```

字段含义（下游最常用）：

| 字段 | 用途 |
|---|---|
| `clauses[]` | 条款树：编号、标题、原文、`spans`（页/字符/bbox/quote）、`type`、`confidence`、`fingerprint` |
| `slots[]` | 事实槽位：金额/日期/比例/合同头字段等；`normalized` 供数值比较；`span` 回原文 |
| `relations[]` | 引用 / 定义 / 优先等边；只描述关系，不判冲突 |
| `tables[]` | 结构化表格，勿从纯文本重建 |
| `units[]` | 按 token 预算切好的上下文片（给下游 LLM）；含 `closure` / `closure_status` |
| `ledger` | **质量账本**：失败页、低置信、未消解引用——不是审阅意见 |
| `document.quality.tier` | A/B/C：下游决定自动 / 人工门槛 |
| `package_id` / `package_hash` | 内容寻址身份；同内容同 ID（剥离易变时间戳后） |

### 1.3 引擎保证什么 / 不保证什么

| 保证 | 不保证（也不提供） |
|---|---|
| 有什么、在哪、有多确定 | 好不好、对不对、差在哪 |
| 可落回 `page + char + bbox` + `quote`（文件坐标系；详见 [anchors.md](./anchors.md)） | 风险分、严重度、修订建议；不在原文件写批注 |
| schema 可校验、哈希可复验 | 意见书 / 审查报告 / diff 结论 |
| 低置信与失败显式记账 | “无差异”“合规通过”之类判断 |

包内字段名黑名单（设计契约）：不得出现  
`risk / severity / finding / diff / conflict / recommendation / violation / score / rank`。

---

## 2. “有报告吗？”

### 2.1 引擎侧有的“报告样”产物

| 名称 | 是什么 | 不是什么 |
|---|---|---|
| `ledger` | 覆盖与损失账本 | 法律意见 |
| `document.quality` | 档位、OCR 页、警告 | 风险评级 |
| `verify` 结果 | `{ok, package_id, package_hash}` | 业务审查结论 |
| CLI `run` 摘要 | 计数与路径 | 给人读的长文报告 |
| `run.model_runs`（可选） | 模型调用遥测 | 审阅 findings |

### 2.2 引擎侧没有的

- 审查意见书、合规报告、修订红线稿  
- 版本比对差异表、冲突列表  
- Finding / Recommendation 结构化结论  

这些全部由**下游智能体或业务系统**基于包自行生成。

---

## 3. 其他智能体怎么用

### 3.1 接入步骤（推荐）

```
1. 拿到 package（文件 / API / 内存）
2. verify：schema + package_hash / package_id
3. 读 ledger + quality.tier → 决定是否强制人工 / 跳过失败页
4. 按任务投影字段（见下表）
5. 需要回原文时调用 locate（`spans` / `quote` / `bbox`，契约见 [anchors.md](./anchors.md)）；需要喂模型时用 units
6. 用 `locate_anchor` 或 `GET /api/locate` 取 `cp.location/1.0`：展示 `citation.label`，跳转用 `hard`，校验用 `soft.quote`；`ambiguous` 不得静默挑选
7. 自己的结论写进自己的产物（finding / opinion / diff），不要回写引擎包；原文件高亮由下游渲染
```

校验示例：

```bash
contractpack verify path/to/out   # 或指向 contract-package.json
```

Python：

```python
from contractpack.engine import Engine

eng = Engine()
pkg = eng.package(eng.parse("合同.pdf"), units=True)
check = eng.verify(pkg)          # {"ok": True, "package_id": ..., "package_hash": ...}
trace = eng.trace(pkg, clause_key="4.2")  # 条款 → span → block 证据链
```

按专业字段检索（合同名称 / 编号 / 单位 / 类型 / 日期 / 承办人 / 当事人），并拿回原文定位：

```bash
# 列出包内全部字段索引（含 location.page / location.char）
contractpack fields path/to/out

# 中文别名或 canonical 名均可
contractpack fields path/to/out --field 合同名称
contractpack fields path/to/out --field 编号 --q GF
```

```python
from contractpack.fields import query_fields, build_field_index

hits = query_fields(pkg, field="承办人")  # location.page / char / clause / source
index = build_field_index(pkg)            # fields["contract.title"] → […]
```

Observe UI（无前端字段面板，仅 API）：`GET /api/fields`、`GET /api/fields?field=合同名称&q=认证`。
原文定位（上游渲染用）：`GET /api/locate?exact=付款&prefix=关于`、`POST /api/locate` `{"clause_key":"3.2"}`。

```python
from contractpack.anchors import locate
from contractpack.observe import locate as locate_run

hit = locate(pkg, exact="验收后三十日内", prefix="甲方应在")
# hit["hits"][0]["citation"]["label"]  → UI 芯片
# hit["hits"][0]["hard"] / ["soft"]     → 跳转与校验
same = locate_run(out_dir, clause_key="3.2")
```

Observe 全表面（Dashboard / HTTP / CLI / Python）对照见 [`observe-surface.md`](./observe-surface.md)。常用离线命令：

```bash
contractpack observe search OUT_DIR -q 认证
contractpack observe content OUT_DIR --kind slots
contractpack observe export-llm OUT_DIR -o context.md
contractpack fields OUT_DIR --field 合同名称
```

```python
from contractpack.observe import search, export_llm, content

hits = search(out_dir, "认证")
ctx = export_llm(out_dir)
slots = content(out_dir, "slots", limit=50)
```

### 3.2 按智能体类型取字段

| 下游角色 | 主要消费 | 注意 |
|---|---|---|
| **审阅 Agent** | `clauses`（可按 `type`/`confidence` 过滤）、`slots`、`relations`、`tables`、`spans` | 低置信或 C 档强制人工；不要重新 OCR/抽关系 |
| **比对 Agent** | 两份包的 `clauses`/`slots`/`fingerprint`/`normalized` | `fingerprint` 只是粗匹配建议；等价判断归你 |
| **问答 / RAG Agent** | `units`（`header`+条款+`closure`）、必要时 `clauses` | `units` 不是全文；看 `closure_status` / `dropped_refs` |
| **编排 / 编排器** | `package_id`、`ledger`、`quality`、`run.versions` | 用账本做路由与重试策略，不要把判断塞回引擎 |
| **证据 / 审计 Agent** | `trace`、`spans`、`page_map`、`package_hash` | 结论必须能指回原文区间 |

### 3.3 最小消费契约（下游 checklist）

- [ ] 先 `verify`，哈希不一致则拒绝消费  
- [ ] 读 `ledger.failed_pages` / `low_confidence` / `unresolved_refs`  
- [ ] 展示给人看时用原文；做数值/日期比较时用 `slots[].normalized`（并尊重 `norm_ops`）  
- [ ] 引用检查走 `relations`，不要正则重抽  
- [ ] 表格走 `tables`，不要从纯文本重建  
- [ ] LLM 调用优先 `units`；`closure_status != closed` 时不得假装上下文完整  
- [ ] **禁止**把引擎包当成“已含审查结论”的报告  

### 3.4 审阅 / 比对怎么接（约定，引擎不实现）

**审阅**

```
过滤 clauses → 挂 checklist → locate 取 citation/hard/soft 回原文
  → status=ambiguous 则人工消歧 → 证据门 → 写出 finding（下游 schema）
  → 下游按文件坐标或 quote 在 PDF/DOCX 上画标记（引擎不写回）
```

**比对**

```
包 A + 包 B
  → key / path / fingerprint 粗对齐
  → normalized 文本 diff + slots delta
  → unmatched 显式列出
  → 人工确认 → 写出 diff / conflict（下游 schema）
```

---

## 4. 会不会“分几轮、按事务”再做审查和比对？

### 4.1 引擎会不会？

**不会。**

| 问题 | 答案 |
|---|---|
| 引擎解析完后会不会自动再开审查轮？ | 否 |
| 会不会按“付款条款事务 / 违约事务”多轮继续调模型？ | 否 |
| 引擎有没有 `/review` `/compare` `/findings`？ | 无（刻意不做） |

引擎流水线是 **S0→S6 一次打包**：解析 / 结构 / 槽位 / 关系 /（可选）units → 产出一个不可变包。  
内部模型任务默认 **单轮、无状态、批处理**；仅表格跨页与条款截断允许 **≤2 轮续接**，目的是把切断的文本接上，不是做业务审查。

### 4.2 下游智能体可不可以？

**可以，而且这正是推荐形态。**

把 Contract Package 当成**只读事实底座**，编排器按事务拆多轮，例如：

```
Round 0  解析：contractpack → package_id（本仓库）
Round 1  审阅-主体与签约：读 clauses[type=party] + slots
Round 2  审阅-付款：读 clauses[type=payment] + slots + relations
Round 3  审阅-违约与争议：……
Round N  比对：两 package_id 对齐与 diff（另一 Agent）
Round N+1 汇总意见书（再另一 Agent）
```

要点：

- **每轮输入**应是：`package_id`（或包 JSON）+ 本轮关注的 clause keys / unit ids + 下游自己的规则/checklist。  
- **每轮输出**应是下游自己的产物（finding 列表、对齐表、意见草稿），**不要**改写 `contract-package.json`。  
- 包是不可变的；同一 `doc_id + versions` 重复解析应拿到同一内容哈希（易变时间戳已剥离）。  
- 需要证据时调用 `trace(clause_key)` 或直接用 `spans`，保证结论可回原文。

### 4.3 两种“多轮”不要混

| 种类 | 谁做 | 目的 | 轮数 |
|---|---|---|---|
| 解析续接多轮 | 引擎内部 | 接上被切断的表格/条款文本 | ≤2 |
| 业务事务多轮 | 下游智能体编排 | 审查、比对、汇总、人机确认 | 由编排器决定 |

---

## 5. 常用命令速查

```bash
# 解析并写出包
contractpack run 合同.pdf --out ./out [--units]

# 校验包
contractpack verify ./out

# 条款证据链
contractpack trace ./out --clause 4.2

# 查看路由（不落包）
contractpack route 合同.pdf --explain
```

Schema 与 ID 规则：

- `schemas/package.schema.json`
- `docs/contracts/ids-and-hashing.md`

---

## 6. 给 Agent 的系统提示词片段（可直接粘贴）

```
你消费的是 Contract Package (cp/1.0)，不是审查报告。
只用包内事实：clauses / slots / relations / tables / units / ledger / spans。
不要发明风险等级或修订建议，除非用户明确要求你作为「审阅智能体」另行产出，
且产出必须单独成文，并每条结论附 page+char span 证据。
若 ledger 显示 failed_pages、low_confidence 或 unresolved_refs，先声明数据缺口再判断。
units.closure_status 非 closed 时，不得假设引用上下文完整。
fingerprint / normalized 仅供匹配与比较辅助，等价与冲突由你或规则显式裁定。
```

---

## 7. 相关文档

| 文档 | 用途 |
|---|---|
| `docs/合同解析引擎-精简设计-v3.0.md` | 包契约与下游约定 |
| `docs/边界锁定与设计核对-v1.0.md` | In/Out、越界信号 |
| `docs/小模型解析大文件-详细设计-v1.0.md` | 引擎内单轮/续接边界 |
| `docs/检索与多视角投影-设计附录-v0.1.md` | 取数投影（仍不做判断） |
| `docs/contracts/ids-and-hashing.md` | ID 与哈希 |
| `docs/contracts/anchors.md` | 文件锚定 / quote / bbox / locate API (`cp.location/1.0`) |
| `docs/archive/合同处理引擎-精简设计-v2.0.md` | 历史：曾含 S7 审阅 / S8 比对（已移出） |
