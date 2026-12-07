# ContractPack

Structure-first, evidence-anchored parsing engine for large contracts.

**Status: 0.0.1 — name reservation placeholder.** The first functional release is 0.1.0.

## Scope

ContractPack only parses. It turns a contract (DOCX / PDF / scanned PDF / OFD / ...) into a
**Contract Package**: a structured, addressable, replayable representation. It does **not**
review, score, compare, or draft; those are downstream consumers.

Deliverable: `Contract Package` with blocks, clause trees, tables, slots, relations, units,
and a trace from every span back to page/bbox in the source file.

## Install (placeholder)

```bash
pip install contractpack
contractpack --version
```

## Layout

```
src/contractpack/
  __init__.py      version only
  cli.py           CLI entry point (subcommands reserved for 0.1.0)
tests/
  test_smoke.py
```

## Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## License

Apache-2.0. See `LICENSE`.
