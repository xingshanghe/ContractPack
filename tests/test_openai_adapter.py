"""OpenAI-compat adapter unit tests (no network)."""

from __future__ import annotations

import json
from typing import Any

from contractpack.config import load_config
from contractpack.models.adapters.openai_compat import OpenAICompatAdapter
from contractpack.models.factory import build_gateway
from contractpack.models.gateway import ModelRequest


def test_openai_compat_parses_json_response(monkeypatch) -> None:
    adapter = OpenAICompatAdapter(base_url="http://127.0.0.1:9/v1", timeout_s=1.0)

    class _Resp:
        def __enter__(self) -> Any:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            payload = {
                "choices": [{"message": {"content": '{"is_heading": true, "level": 2}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(
        "contractpack.models.adapters.openai_compat.urllib.request.urlopen",
        lambda *a, **k: _Resp(),
    )
    req = ModelRequest(
        task_id="is_heading",
        task_ver="1.0",
        alias="small",
        model="qwen",
        model_ver="qwen@1",
        prompt="hi",
        prompt_hash="sha256:x",
        output_schema={},
        input_tokens_est=10,
        budget_in=100,
        budget_out=50,
        temperature=0.0,
        seed=7,
        grammar="json_schema",
    )
    res = adapter.invoke(req)
    assert res.error is None
    assert res.output == {"is_heading": True, "level": 2}


def test_build_gateway_defaults_to_fake() -> None:
    cfg = load_config(sets=["parse.models=true"])
    gw = build_gateway(cfg)
    assert gw.health() is True


def test_openai_compat_invalid_json_is_repairable(monkeypatch) -> None:
    adapter = OpenAICompatAdapter(base_url="http://127.0.0.1:9/v1", timeout_s=1.0)

    class _Resp:
        def __enter__(self) -> Any:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            payload = {
                "choices": [{"message": {"content": "not-json"}, "finish_reason": "stop"}],
                "usage": {},
            }
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(
        "contractpack.models.adapters.openai_compat.urllib.request.urlopen",
        lambda *a, **k: _Resp(),
    )
    req = ModelRequest(
        task_id="is_heading",
        task_ver="1.0",
        alias="small",
        model="qwen",
        model_ver="qwen@1",
        prompt="hi",
        prompt_hash="sha256:x",
        output_schema={},
        input_tokens_est=10,
        budget_in=100,
        budget_out=50,
        temperature=0.0,
        seed=7,
        grammar="json_schema",
    )
    res = adapter.invoke(req)
    assert res.output is None
    assert res.error is None  # repair path must remain open
