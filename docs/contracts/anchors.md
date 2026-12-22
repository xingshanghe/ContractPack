# Anchors — file-space location contract

> Structural “where” only (SCOPE). No review findings; no writing highlights into source files.
> Schema: `schemas/package.schema.json` → `$defs.span` / `$defs.textQuote`.
> Code: `contractpack.anchors`.

## Goal

Give downstream agents enough selectors to re-find a passage in the **file coordinate system** (or package text stream), then let the renderer mark the original PDF/DOCX.

## Multi-selector span

```json
{
  "page": 7,
  "char": [1203, 1388],
  "bbox": [72.0, 300.0, 520.0, 360.0],
  "coord_space": "pdf_user_space",
  "quote": {
    "exact": "付款期限为验收后三十日内",
    "prefix": "甲方应在",
    "suffix": "支付合同价款"
  }
}
```

| Field | Required | Meaning |
|---|---|---|
| `page` | yes | 1-based page (DOCX may be logical page 1) |
| `char` | yes | `[start, end)` in **package** text stream |
| `bbox` | no | Axis-aligned box `[x0, y0, x1, y1]` in file space |
| `coord_space` | when `bbox` set | `pdf_user_space` (PDF pts, origin bottom-left) or `package` |
| `quote` | recommended | W3C-style TextQuote: `exact` + optional `prefix`/`suffix` |

Limits: `exact` ≤ 200 chars; `prefix`/`suffix` ≤ 40.

## Resolve priority (downstream)

1. `clause.key` (stable within package)
2. `quote` (`exact` + `prefix`/`suffix`)
3. `page` + `char` (package stream)
4. `bbox` (file geometry, if present)

## `resolve_status`

Used by `locate_anchor` (does not mutate the package):

| Status | Meaning |
|---|---|
| `exact` | Exactly one hit |
| `ambiguous` | Multiple hits — do not silently pick one |
| `unresolved` | Zero hits |

## Format notes

| Format | Hard anchor | Soft anchor |
|---|---|---|
| PDF text | `page` + optional `bbox` (`pdf_user_space`) | `quote` |
| DOCX | `block_id` / package `char`; no fake page bbox | `quote` |
| OCR | bbox only when recognizer provides boxes | `quote` + `page` |
| Plain/HTML | package `char` | `quote` |

## Config

`route.pdf_geometry`: `auto` | `on` | `off` (default `auto`).

- `auto`: enrich PDF block/span `bbox` only if `pypdfium2` is importable.
- Does **not** replace pypdf text extraction; geometry is enrich-only via quote alignment.
- Baseline / hash-stable runs should set `route.pdf_geometry=off`.

## Out of scope

- Writing PDF QuadPoints / DOCX comments into the source file
- Risk / finding / recommendation fields
- Screen / viewport pixel coordinates
