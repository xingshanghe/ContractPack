"""JSON Schema helpers."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

# Prefer repo schemas/ (editable); fall back to packaged copy under contractpack/schemas/.
_CANDIDATES = [
    Path(__file__).resolve().parents[2] / "schemas" / "package.schema.json",
    Path(__file__).resolve().parent / "schemas" / "package.schema.json",
]


@lru_cache(maxsize=1)
def package_schema_path() -> Path:
    for path in _CANDIDATES:
        if path.is_file():
            return path
    raise FileNotFoundError("package.schema.json not found; expected under schemas/")


@lru_cache(maxsize=1)
def load_package_schema() -> dict[str, Any]:
    return json.loads(package_schema_path().read_text(encoding="utf-8"))


def validate_package(pkg: dict[str, Any]) -> list[str]:
    schema = load_package_schema()
    validator = Draft202012Validator(schema)
    return sorted({e.message for e in validator.iter_errors(pkg)})
