# Observe surface — UI / HTTP / CLI / Python parity

> **Rule:** real dashboard operations land in the Python facade first, then HTTP + CLI.
> Do not ship UI-only business features. Pure chrome (language, timeline transport, copy, pane drag) is exempt.
>
> Agent-facing OpenAI tools + MCP (same facade, separate package `contractpack.tools`):
> see [`llm-tools.md`](./llm-tools.md). User-facing overview: [`../使用说明.md`](../使用说明.md).

## Architecture

| Layer | Module | Role |
|---|---|---|
| Library | `contractpack.observe.facade` (+ `profiles` / `runs` / `settings_file`) | Source of truth for offline ops |
| HTTP | `contractpack observe ui` → `/api/*` | Thin adapters over facade + `ObserveSession` |
| CLI | `contractpack observe …` | Offline → facade; session → `ObserveClient` |
| Python | `from contractpack.observe import search, …` | Same facade |

Session-only state (live jobs queue, active-run pointer, multipart pack into shared out) requires a running `observe ui`. Offline commands work on a run directory without the server.

## Parity matrix

| Capability | UI | HTTP | CLI | Python |
|---|---|---|---|---|
| Pack / 解析 | Pack button | `POST /api/pack` | `observe pack FILES --base-url …` · also `contractpack run` | `ObserveClient.pack` / `run_to_dir` |
| Profile (models on/off) | Toolbar select before Pack (`""` = rules-only) | `PUT /api/settings` | `observe settings set …` | `settings_update` / client |
| Provider group override | Settings (engine) providers | `PUT /api/settings` `{provider_groups}` / legacy `{provider_urls}` (http(s); metadata hosts blocked). Stored in `settings.sqlite` (migrates `_observe_ui.json`) | `observe settings set --provider-url name=URL` / `--provider-key name=KEY` | packs apply base_url + in-memory api_key + enabled models→aliases |
| Switch active run | Run select / history | `POST /api/active-run` | `observe active-run REL --base-url …` | `ObserveClient.set_active_run` |
| List runs | Run select | `GET /api/runs` | `observe runs --out ROOT` | `runs_list` |
| History | History pane | `GET /api/history` | `observe history --out ROOT` | `history_list` |
| Jobs status | Status bar | `GET /api/jobs` | `observe jobs --base-url …` | `ObserveClient.jobs` |
| Search | Search box | `GET /api/search?q=` | `observe search PATH -q …` | `search` |
| Content tabs | Tabs | `GET /api/content?kind=` | `observe content PATH --kind …` | `content` |
| Relations graph | Graph toggle | `GET /api/content?kind=relations&as=graph` | `observe content … --as graph` | `content(..., as_view="graph")` |
| Clause / unit detail | List click | `/api/clause` `/api/unit` | `observe clause` / `observe unit` | `clause` / `unit` |
| Export LLM | Export button | `GET /api/export/llm` | `observe export-llm PATH` | `export_llm` |
| Model runs / IO | LLM tab | `/api/models` `/api/model-io` | `observe model-runs` / `model-io` | `models` / `model_io` |
| Package / run summary | Package pane | `/api/package` `/api/run` | `observe package` / `summary` | `package_summary` / `run_summary` |
| Spans / events | Timeline | `/api/spans` `/api/events` | `observe spans` / `events` | `spans` / `events` |
| Fields index | *(no UI)* | `GET /api/fields` | `contractpack fields` | `fields` / `contractpack.fields` |
| Locate / 原文定位 | *(no UI)* | `GET /api/locate` · `POST /api/locate` | `observe locate PATH --exact …` | `locate` / `ObserveClient.locate` |
| Open local file | File chip | `POST /api/open-file` | `observe open-file FILE --base-url …` | `ObserveClient.open_file` |
| Raw HTTP | — | any `/api/*` | `observe call METHOD PATH` | `ObserveClient.request` |

### Chrome (no backend parity required)

Language toggle, settings popover chrome, pane sashes, timeline play/pause/scrub/speed, Live polling toggle, clipboard Copy, file-picker chrome.

## Examples

```bash
# Offline (run directory)
contractpack observe search workspace/output/sample -q 付款
contractpack observe locate workspace/output/sample --exact 付款 --prefix 关于
contractpack observe content workspace/output/sample --kind clauses --limit 20
contractpack observe export-llm workspace/output/sample -o /tmp/ctx.md
contractpack observe runs --out workspace/output
contractpack observe settings set --out workspace/output --profile ollama --models-enabled \
  --provider-url ollama=http://127.0.0.1:11434/v1

# Session (dashboard must be running)
contractpack observe ui --out workspace/output --port 8765 --no-open
contractpack observe pack workspace/input/sample.docx --base-url http://127.0.0.1:8765
contractpack observe jobs --base-url http://127.0.0.1:8765
contractpack observe active-run 2026-12-08/sample/abc123 --base-url http://127.0.0.1:8765
```

```python
from contractpack.observe import locate, search, export_llm, ObserveClient

hits = search("workspace/output/sample", "付款")
loc = locate("workspace/output/sample", exact="付款", prefix="关于")
ctx = export_llm("workspace/output/sample", keys=["1.1"])

client = ObserveClient("http://127.0.0.1:8765")
client.update_settings(profile="ollama", models_enabled=True)
client.pack(["workspace/input/sample.docx"])
```
