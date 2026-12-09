"""OpenAI-compatible chat completions adapter (vLLM / SGLang / Ollama / llama.cpp server)."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from contractpack.models.gateway import Capabilities, ModelRequest, ModelResult
from contractpack.models.json_extract import extract_json


@dataclass
class OpenAICompatAdapter:
    base_url: str
    api_key_env: str | None = None
    api_key: str | None = None
    timeout_s: float = 60.0
    default_caps: Capabilities | None = None

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        key = (self.api_key or "").strip()
        if not key and self.api_key_env:
            key = os.environ.get(self.api_key_env, "")
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def invoke(self, req: ModelRequest) -> ModelResult:
        started = time.perf_counter()
        url = self.base_url.rstrip("/") + "/chat/completions"
        body: dict[str, Any] = {
            "model": req.model,
            "temperature": req.temperature,
            "seed": req.seed,
            "max_tokens": req.budget_out,
            "messages": [
                {"role": "system", "content": "Return JSON only. No markdown fences."},
                {"role": "user", "content": req.prompt},
            ],
        }
        if req.grammar == "json_schema" or req.output_schema:
            # Best-effort structured output for OpenAI-compatible servers (incl. Ollama).
            body["response_format"] = {"type": "json_object"}

        raw = ""
        try:
            data = json.dumps(body).encode("utf-8")
            request = urllib.request.Request(url, data=data, headers=self._headers(), method="POST")
            with urllib.request.urlopen(request, timeout=self.timeout_s) as resp:
                raw = resp.read().decode("utf-8")
            payload = json.loads(raw)
            message = payload["choices"][0]["message"]
            content = message.get("content") or ""
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False)
            usage = payload.get("usage") or {}
            parsed = extract_json(content)
            # Leave error=None on bad JSON so TaskExecutor can repair/escalate
            # (same contract as FakeAdapter).
            return ModelResult(
                output=parsed,
                raw=content,
                model=req.model,
                model_ver=req.model_ver,
                tokens_in=int(usage.get("prompt_tokens") or req.input_tokens_est),
                tokens_out=int(usage.get("completion_tokens") or 0),
                finish=str(payload["choices"][0].get("finish_reason") or "stop"),
                latency_ms=int((time.perf_counter() - started) * 1000),
                prompt_hash=req.prompt_hash,
                cache="miss",
                error=None,
            )
        except urllib.error.HTTPError as exc:
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                err_body = str(exc)
            if exc.code in {408, 429} or exc.code >= 500:
                err = "model_timeout" if exc.code == 408 else "model_unavailable"
            else:
                err = "model_unavailable"
            return ModelResult(
                output=None,
                raw=err_body or raw,
                model=req.model,
                model_ver=req.model_ver,
                tokens_in=req.input_tokens_est,
                tokens_out=0,
                finish="error",
                latency_ms=int((time.perf_counter() - started) * 1000),
                prompt_hash=req.prompt_hash,
                cache="miss",
                error=err,
            )
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, IndexError) as exc:
            timed_out = isinstance(exc, TimeoutError)
            if isinstance(exc, urllib.error.URLError):
                reason = getattr(exc, "reason", None)
                timed_out = isinstance(reason, TimeoutError) or "timed out" in str(reason).lower()
            err = "model_timeout" if timed_out else "model_unavailable"
            return ModelResult(
                output=None,
                raw=raw or str(exc),
                model=req.model,
                model_ver=req.model_ver,
                tokens_in=req.input_tokens_est,
                tokens_out=0,
                finish="error",
                latency_ms=int((time.perf_counter() - started) * 1000),
                prompt_hash=req.prompt_hash,
                cache="miss",
                error=err,
            )

    def capabilities(self, alias: str) -> Capabilities:
        _ = alias
        return self.default_caps or Capabilities(
            context_window=8192,
            json_schema=True,
            vision=False,
            grammar="json_schema",
        )

    def health(self) -> bool:
        url = self.base_url.rstrip("/") + "/models"
        try:
            request = urllib.request.Request(url, headers=self._headers(), method="GET")
            with urllib.request.urlopen(request, timeout=min(10.0, self.timeout_s)) as resp:
                return 200 <= resp.status < 300
        except Exception:  # noqa: BLE001
            return False
