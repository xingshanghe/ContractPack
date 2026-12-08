# IDs and Hashing

Canonical rules for content-addressable IDs. Implementation: `contractpack.hashing`.

## Canonical JSON

- Serialize with JCS (RFC 8785) semantics: sorted object keys, no insignificant whitespace,
  stable number encoding.
- Hashing always runs on the canonical byte string (UTF-8).

## IDs

| ID | Rule | Stability |
|---|---|---|
| `doc_id` | `"doc_" + base32(sha256(blob))[:26]` (lowercase Crockford) | Same bytes → same ID |
| `run_id` | `"run_" + ulid/uuid` per execution | Unique per run; `replay_of` may point back |
| `page_id` | `sha256(blob \|\| page_no \|\| parser_ver \|\| ocr_ver)` hex | Changes when OCR/parser version changes |
| `package_hash` | `sha256(canonical(package without volatile fields))` | Content-stable |
| `package_id` | `"pkg_" + base32(package_hash)[:26]` | Same content → same ID |

### Volatile fields stripped before `package_hash`

- `run.run_id`, `run.replay_of` (execution identity, not content)
- `run.started_at`, `run.finished_at`
- Any wall-clock timestamps under `run`
- Transport-only `_links` / ETag helpers if present

## Cache key

Must include **all** stage versions that can change output:

```
cache_key = sha256(canonical({
  "doc_id", "parser", "ocr_model", "rules", "structure", "prompt", "schema"
}))
```

Missing a version component is a bug: upgrades must invalidate cache.

## Guarantees

- Two serializations of the same logical package (different key order) yield the same hash.
- OCR model version change always changes `page_id` and cache keys.
- Engine does **not** claim model byte-determinism; replay in `cache` mode replays stored artifacts.
