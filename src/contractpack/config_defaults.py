"""Built-in defaults (parse.models=auto: rules-first, escalate when needed)."""

from __future__ import annotations

from typing import Any

CONFIG_SCHEMA_VER = "cfg/1.2"

DEFAULT_CONFIG: dict[str, Any] = {
    "engine": {
        "max_bytes": 200 * 1024 * 1024,
        "fail_fast": False,
    },
    "route": {
        "rules_ver": "rules-1.0.0",
        "pdf_text_full": 0.80,
        "pdf_text_min": 0.05,
        "chars_per_page": 1800,
        "max_pages": 800,
        "ocr_engine": "auto",
        "ocr_lang": "chi_sim+eng",
        "ocr_dpi": 200,
        "pdf_geometry": "auto",
    },
    "parse": {
        "stages": ["S0", "S1", "S2", "S3", "S4", "S5", "S6"],
        "models": "auto",
        "doc_role": "contract",
        "heading_threshold": 0.60,
        "heading_ambiguous_low": 0.35,
        "orphan_confidence": 0.60,
        "orphan_salvage": True,
        "orphan_salvage_min_chars": 20,
        "slot_min_confidence": 0.60,
        "slot_fuzzy": 0.95,
        "max_clause_chars": 8000,
        "units_budget": 2400,
        "chars_per_token": 1.6,
    },
    "models": {
        "gpu_concurrency": 8,
        "doc_concurrency": 2,
        "timeout_s": 60.0,
        "providers": {
            "fake": {
                "type": "fake",
                "base_url": None,
                "api_key_env": None,
                "timeout_s": 60.0,
                "fixture_dir": "tests/fixtures/model",
            }
        },
        "aliases": {
            "small": {
                "provider": "fake",
                "model": "fake-small",
                "model_ver": "fake-small@1",
                "context_window": 4096,
                "json_schema": True,
                "vision": False,
                "grammar": "json_schema",
            },
            "mid": {
                "provider": "fake",
                "model": "fake-mid",
                "model_ver": "fake-mid@1",
                "context_window": 8192,
                "json_schema": True,
                "vision": False,
                "grammar": "json_schema",
            },
        },
        "tasks": {
            "is_heading": {
                "model": "small",
                "batch_max": 8,
                "budget_in": 700,
                "budget_out": 80,
                "temperature": 0.0,
                "seed": 7,
            },
            "repair_numbering": {
                "model": "mid",
                "escalate_to": "mid",
                "batch_max": 1,
                "budget_in": 1800,
                "budget_out": 120,
                "temperature": 0.0,
                "seed": 7,
            },
            "extract_slots": {
                "model": "mid",
                "escalate_to": "mid",
                "batch_max": 6,
                "budget_in": 1800,
                "budget_out": 300,
                "temperature": 0.0,
                "seed": 7,
            },
            "classify_clause": {
                "model": "small",
                "batch_max": 8,
                "budget_in": 500,
                "budget_out": 40,
                "temperature": 0.0,
                "seed": 7,
            },
            "page_triage": {"model": "small", "batch_max": 1, "budget_in": 400, "budget_out": 40},
            "link_ref": {"model": "mid", "batch_max": 4, "budget_in": 1200, "budget_out": 120},
            "match_definition": {"model": "small", "batch_max": 4, "budget_in": 800, "budget_out": 80},
            "table_continue": {"model": "mid", "batch_max": 1, "budget_in": 1800, "budget_out": 300},
            "table_structure": {"model": "mid", "batch_max": 1, "budget_in": 1800, "budget_out": 300},
        },
    },
    "cache": {
        "enabled": True,
        "backend": "memory",
        "dir": ".contractpack/cache",
        "ttl_days": 180,
        "store_failures": False,
    },
    "telemetry": {
        "log_jsonl": True,
        "store_prompts": False,
        "store_responses": False,
        "otel": False,
        "redact_pii": True,
    },
}
