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

Used by `locate` / `locate_anchor` (does not mutate the package):

| Status | Meaning |
|---|---|
| `exact` | Exactly one hit |
| `ambiguous` | Multiple hits — do not silently pick one |
| `unresolved` | Zero hits |

## Upstream locate API (`cp.location/1.0`)

Upstream apps should call one locate surface and render from the returned envelope.
Clickable chips are display-only; jump/highlight still uses hard + soft anchors.
The package does **not** store original-file line numbers. Locate returns several
ready-made labels in `citation.labels`; the frontend may pick any of them.
`citation.label` remains the default (`clause · page`).
A hit may be a fragment, so every location has a start and an end.
`hard.char` is `[start, end)` in the package stream.
`hard.page` / `hard.page_end` are the first and last pages of that fragment.
`hard.line.start` / `hard.line.end` are 1-based extracted-block orders in the package stream.
`hard.line.page_start` / `hard.line.page_end` are the page-local extracted-block orders
of the first and last overlapping blocks.
`hard.line.source` is always `null`. `citation.span.start` / `citation.span.end`
repeat page, char, line, and block_id for the two ends.
`citation.labels.package_line` uses `file:L2` for a single block and `file:L2-3`
when the fragment covers more than one extracted block. Parsers skip blank lines,
so `L2` can differ from the original TXT/MD file line. `page_char` / `file_char`
use package-stream `char` offsets. Multi-page `clause_key` hits omit `page_char`
and use `p1-2` in page labels.

| Surface | Call |
|---|---|
| Python | `from contractpack.anchors import locate` · `from contractpack.observe import locate` |
| HTTP | `GET /api/locate?...` · `POST /api/locate` JSON |
| CLI | `contractpack observe locate OUT --exact …` |
| Agent tool | `locate_anchor` |

Selectors (at least one): `exact` (+ optional `prefix`/`suffix`), `clause_key`, `slot_id`, `block_id`, `char`.
When several selectors are present they are combined with AND. Optional filter: `page`.
`clause_key` returns one hit for the whole clause, including heading + body spans.

```json
{
  "ok": true,
  "schema": "cp.location/1.0",
  "package_id": "…",
  "document": {
    "doc_id": "…",
    "source": "合同.pdf",
    "format": "pdf",
    "pages": 12,
    "page_map": [{"page": 7, "width": 595.0, "height": 842.0, "status": "ok"}]
  },
  "query": {"exact": "验收后三十日内", "prefix": "甲方应在", "suffix": "支付"},
  "status": "exact",
  "count": 1,
  "hits": [
    {
      "hit_id": "3.2:7:1203-1210",
      "citation": {
        "label": "3.2 · p7",
        "ref": "3.2:7:1203-1210",
        "quote": "验收后三十日内",
        "kind": "clause_page",
        "labels": {
          "clause_page": "3.2 · p7",
          "file_page": "合同.pdf:p7",
          "page_char": "p7:1203-1210",
          "file_char": "合同.pdf:1203-1210",
          "package_line": "合同.pdf:L18",
          "block": "b_17",
          "hit": "3.2:7:1203-1210",
          "quote": "验收后三十日内"
        },
        "span": {
          "start": {"page": 7, "char": 1203, "line": 18, "block_id": "b_17"},
          "end": {"page": 7, "char": 1210, "line": 18, "block_id": "b_17"}
        }
      },
      "text": "验收后三十日内",
      "precision": {"text": "snippet", "geometry": "block"},
      "hard": {
        "clause_key": "3.2",
        "block_id": "b_17",
        "page": 7,
        "page_end": 7,
        "char": [1203, 1210],
        "bbox": [72.0, 300.0, 520.0, 360.0],
        "coord_space": "pdf_user_space",
        "page_size": {"width": 595.0, "height": 842.0, "unit": "pt", "origin": "bottom_left"},
        "bbox_norm": [0.121, 0.572, 0.874, 0.644],
        "line": {
          "start": 18,
          "end": 18,
          "page_start": 4,
          "page_end": 4,
          "source": null,
          "kind": "extracted_block",
          "block_id": "b_17",
          "block_start": "b_17",
          "block_end": "b_17"
        }
      },
      "soft": {
        "quote": {"exact": "验收后三十日内", "prefix": "甲方应在", "suffix": "支付合同价款"}
      },
      "render": {
        "jump": {"page": 7, "clause_key": "3.2"},
        "highlight": {"prefer": "bbox", "fallback": ["quote_search", "page"], "bbox_precision": "block"},
        "verify": "quote"
      }
    }
  ],
  "render": {
    "coord_policy": "file_space",
    "forbid_screen_pixels": true,
    "priority": ["clause_key", "quote", "page_char", "bbox"],
    "viewer": "pdfjs_or_snapshot"
  }
}
```

Renderer recipe:

1. Show any `citation.labels.*` chip the frontend prefers; default is `citation.label`.
2. Open the original file named by `document.source` (basename), jump to `hard.page` / `hard.clause_key`.
3. If `hard.bbox` exists, convert file coords (or `bbox_norm`) onto the current PDF.js viewport and draw an overlay. Current geometry is **block-level**, so tighten with `soft.quote` search in the text layer.
4. If there is no bbox (DOCX / missing geometry), search `soft.quote` in the rendered text.
5. If `status=ambiguous`, show all hits; do not pick one.

`bbox_norm` is derived at response time: page-relative `0–1`, origin top-left, y down. It is still file-space, not viewport pixels.

## Format notes

| Format | Hard anchor | Soft anchor |
|---|---|---|
| PDF text | `page` + optional `bbox` (`pdf_user_space`) | `quote` |
| DOCX | `block_id` / package `char`; no fake page bbox | `quote` |
| OCR | bbox only when recognizer provides boxes | `quote` + `page` |
| Plain/HTML | package `char` | `quote` |
| Line numbers | `hard.line.start` / `end` = extracted block order of the fragment; `hard.line.source` is unavailable | — |

## Config

`route.pdf_geometry`: `auto` | `on` | `off` (default `auto`).

- `auto`: enrich PDF block/span `bbox` only if `pypdfium2` is importable.
- Does **not** replace pypdf text extraction; geometry is enrich-only via quote alignment.
- Baseline / hash-stable runs should set `route.pdf_geometry=off`.

## Out of scope

- Writing PDF QuadPoints / DOCX comments into the source file
- Risk / finding / recommendation fields
- Screen / viewport pixel coordinates
