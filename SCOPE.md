# ContractPack Scope

> One-line boundary: **answer only "what is in the contract, where, and how certain"; never "is it good / correct / different".**

This document freezes the product boundary for CI and development. Design detail lives in
`docs/边界锁定与设计核对-v1.0.md` and `docs/合同解析引擎-精简设计-v3.0.md`.

## In (do)

| Dimension | In |
|---|---|
| Input | DOCX / PDF (text) / scanned PDF / image / TXT / MD / RTF / HTML / legacy DOC / OFD |
| Processing | Route, parse, layout, OCR, structure, slots, relations, packing |
| Output | Contract Package (`cp/1.0`) — structured, addressable, replayable |
| Judgment | Structural only: is-it / where / which-candidate |
| Library API | `parse` / `package` / `trace` / `replay` / `verify` |
| Data | Raw text, spans, bbox, slots, reference edges, ledger |
| Model tasks | `extract` / `classify` / `select` / `repair` / `continue` / `detect_structure` |

## Out (do not; no hooks)

| Dimension | Out |
|---|---|
| Drafting | Template generation, clause drafting |
| Review | Risk scoring, compliance judgment, opinions, findings |
| Compare | Diff conclusions, conflict rules, similarity verdicts |
| Lifecycle | Approval, signing, archive, obligation ledger |
| API paths | `/review`, `/compare`, `/findings`, `/opinions` |
| Field names | `risk`, `severity`, `finding`, `diff`, `conflict`, `recommendation`, `violation`, `score`, `rank` |
| Model tasks | `judge`, `evaluate`, `score`, or prompts that ask for fairness / advice |

## Grey-zone (in-bounds)

| Capability | Why in-bounds |
|---|---|
| `fingerprint` | Content hash for match *suggestion*, not a sameness verdict |
| `slots` | Fact extraction only |
| `relations` | Structural edges only; no conflict judgment |
| `units` | Budgeted slices; `closure` is reference closure, not a conclusion |
| `classify_clause` | Type label only, not risk grade |
| `confidence` | Extraction reliability (ideally calibrated), not legal quality |

## Overstep signals (stop and fix scope)

- "Just add a risk field"
- Downstream asks the package for a ready-made diff list
- Model tasks start with "please evaluate…"
- Report templates land in this repository
- `units` contain rewrite suggestions

## CI assertions

1. Schema field blacklist (see Out field names).
2. API path blacklist (when OpenAPI exists).
3. `TaskRegistry` name whitelist / forbidden verbs.
4. Prompt keyword scan (no judgmental instructions).
5. Minimal sufficiency: a package alone must answer what / where / how certain.
