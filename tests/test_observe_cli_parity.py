"""CLI observe offline + session client smoke tests."""

from __future__ import annotations

import json
import threading
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

from contractpack.cli import main
from contractpack.observe.client import ObserveClient
from contractpack.observe.web import ObserveHandler, ObserveSession


def _pkg() -> dict:
    return {
        "package_id": "pkg_cli",
        "package_hash": "b" * 64,
        "document": {"source": "c.docx", "format": "docx", "pages": 1, "quality": {"tier": "A"}},
        "run": {"run_id": "run_cli", "model_runs": []},
        "blocks": [],
        "clauses": [
            {
                "key": "1.1",
                "number": "1.1",
                "title": "付款",
                "text": "支付30%",
                "type": "payment",
            }
        ],
        "slots": [],
        "units": [],
        "tables": [],
        "relations": [],
        "ledger": {},
    }


def _write_pkg(tmp: Path) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "contract-package.json").write_text(json.dumps(_pkg(), ensure_ascii=False), encoding="utf-8")
    return tmp


def test_cli_observe_search_and_export(tmp_path: Path, capsys) -> None:
    out = _write_pkg(tmp_path / "run")
    assert main(["observe", "search", str(out), "-q", "30%"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True
    assert data["count"] >= 1

    dest = tmp_path / "ctx.md"
    assert main(["observe", "export-llm", str(out), "-o", str(dest)]) == 0
    exported = json.loads(capsys.readouterr().out)
    assert exported["ok"] is True
    assert dest.is_file()
    assert "30%" in dest.read_text(encoding="utf-8")


def test_cli_observe_settings_and_runs(tmp_path: Path, capsys) -> None:
    root = tmp_path / "output"
    dated = root / "2026-12-08" / "doc" / "xyz"
    _write_pkg(dated)

    assert main([
        "observe",
        "settings",
        "set",
        "--out",
        str(root),
        "--models-enabled",
        "--provider-url",
        "ollama=http://127.0.0.1:11434/v1",
    ]) == 0
    set_payload = json.loads(capsys.readouterr().out)
    assert set_payload["ok"] is True
    assert set_payload["models_enabled"] is True

    assert main(["observe", "settings", "show", "--out", str(root)]) == 0
    show = json.loads(capsys.readouterr().out)
    assert show["provider_urls"]["ollama"].endswith("/v1")

    assert main(["observe", "runs", "--out", str(root)]) == 0
    runs = json.loads(capsys.readouterr().out)
    assert runs["ok"] is True
    assert any(r["rel"].endswith("/xyz") for r in runs["runs"])


def test_observe_client_settings_roundtrip(tmp_path: Path) -> None:
    session = ObserveSession(out_dir=tmp_path)
    handler = partial(ObserveHandler, session=session)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = ObserveClient(f"http://127.0.0.1:{port}")
        updated = client.update_settings(
            models_enabled=True,
            provider_urls={"ollama": "http://127.0.0.1:11434/v1"},
        )
        assert updated["models_enabled"] is True
        assert updated["provider_urls"]["ollama"].endswith("/v1")
        jobs = client.jobs()
        assert jobs["ok"] is True
        assert "jobs" in jobs
    finally:
        server.shutdown()
        server.server_close()


def test_provider_urls_snapshot_passed_to_runner(tmp_path: Path) -> None:
    captured: dict = {}

    def fake_runner(source, out, **kwargs):
        captured.update(kwargs)
        return {
            "package_id": "pkg_fake",
            "run": {"run_id": "run_fake", "model_runs": []},
            "document": {"pages": 1},
            "clauses": [],
            "slots": [],
            "units": [],
        }

    session = ObserveSession(out_dir=tmp_path)
    session._run_to_dir = fake_runner
    session.models_enabled = True
    session.provider_urls = {"ollama": "http://127.0.0.1:11434/v1"}
    sample = tmp_path / "sample.docx"
    sample.write_bytes(b"PK\x03\x04fake")
    result = session.enqueue_uploads([("sample.docx", sample.read_bytes())])
    assert result["ok"] is True
    # Drain worker
    import time

    for _ in range(50):
        with session.lock:
            if session.jobs and session.jobs[0].status in {"done", "error"}:
                break
        time.sleep(0.05)
    assert captured.get("sets") is not None
    assert "parse.models=auto" in captured["sets"]
    assert any(s.startswith("models.providers.ollama.base_url=") for s in captured["sets"])
    assert session.jobs[0].provider_urls["ollama"].endswith("/v1")


def test_normalize_provider_url_allows_remote_blocks_metadata() -> None:
    from contractpack.observe.profiles import normalize_provider_url
    import pytest

    assert normalize_provider_url("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"
    assert normalize_provider_url("https://api.deepseek.com/v1") == "https://api.deepseek.com/v1"
    assert normalize_provider_url("http://example.com/v1") == "http://example.com/v1"
    with pytest.raises(ValueError):
        normalize_provider_url("http://169.254.169.254/")
    with pytest.raises(ValueError):
        normalize_provider_url("http://metadata.google.internal/")


def test_provider_groups_key_and_models_passed_to_runner(tmp_path: Path, monkeypatch) -> None:
    captured: dict = {}

    def fake_runner(source, out, **kwargs):
        captured.update(kwargs)
        return {
            "package_id": "pkg_fake",
            "run": {"run_id": "run_fake", "model_runs": []},
            "document": {"pages": 1},
            "clauses": [],
            "slots": [],
            "units": [],
        }

    monkeypatch.setattr(
        "contractpack.observe.web.profile_catalog",
        lambda name=None: {
            "profiles": [
                {
                    "name": "ollama",
                    "label": "ollama",
                    "models": [
                        {"alias": "small", "model": "llama3.2:latest", "provider": "ollama"},
                        {"alias": "mid", "model": "llama3.2:latest", "provider": "ollama"},
                    ],
                    "providers": [{"name": "ollama", "type": "openai_compat", "base_url": "http://127.0.0.1:11434/v1"}],
                }
            ],
            "selected": {
                "name": "ollama",
                "models": [
                    {"alias": "small", "model": "llama3.2:latest", "provider": "ollama"},
                    {"alias": "mid", "model": "llama3.2:latest", "provider": "ollama"},
                ],
                "providers": [{"name": "ollama", "type": "openai_compat", "base_url": "http://127.0.0.1:11434/v1"}],
            },
        },
    )

    session = ObserveSession(out_dir=tmp_path)
    session._run_to_dir = fake_runner
    session.models_enabled = True
    session.profile = "ollama"
    session.provider_groups = [
        {
            "id": "ollama",
            "api_key": "sk-test-secret",
            "use_api_key": True,
            "base_url": "https://api.deepseek.com/v1",
            "override_base_url": True,
            "models": [
                {"name": "deepseek-chat", "enabled": True},
                {"name": "deepseek-reasoner", "enabled": True},
            ],
        }
    ]
    session.provider_urls = {"ollama": "https://api.deepseek.com/v1"}
    sample = tmp_path / "sample.docx"
    sample.write_bytes(b"PK\x03\x04fake")
    result = session.enqueue_uploads([("sample.docx", sample.read_bytes())])
    assert result["ok"] is True
    import time

    for _ in range(50):
        with session.lock:
            if session.jobs and session.jobs[0].status in {"done", "error"}:
                break
        time.sleep(0.05)
    sets = captured.get("sets") or []
    assert "parse.models=auto" in sets
    assert any(s == "models.providers.ollama.base_url=https://api.deepseek.com/v1" for s in sets)
    assert not any("api_key_env=" in s for s in sets)
    assert "models.aliases.small.model=deepseek-chat" in sets
    assert "models.aliases.mid.model=deepseek-reasoner" in sets
    assert captured.get("provider_api_keys") == {"ollama": "sk-test-secret"}


def test_build_job_config_sets_chinese_active_provider(monkeypatch) -> None:
    from contractpack.observe import web as observe_web
    from contractpack.observe.web import build_job_config_sets

    # Same model id on small+mid (matches shipped ollama/qwen TOMLs); catalog UI
    # would dedupe to one row — remaps must still cover every alias key.
    monkeypatch.setattr(
        observe_web,
        "profile_alias_rows",
        lambda _name: [
            {"alias": "small", "model": "llama3.2:latest", "provider": "ollama"},
            {"alias": "mid", "model": "llama3.2:latest", "provider": "ollama"},
        ],
    )
    catalog = {
        "profiles": [
            {
                "name": "ollama",
                # UI-deduped shape: only one row when models collide.
                "models": [
                    {"alias": "small", "model": "llama3.2:latest", "provider": "ollama"},
                ],
                "providers": [{"name": "ollama", "type": "openai_compat"}],
            }
        ],
        "selected": {
            "name": "ollama",
            "models": [
                {"alias": "small", "model": "llama3.2:latest", "provider": "ollama"},
            ],
            "providers": [{"name": "ollama", "type": "openai_compat"}],
        },
    }
    groups = [
        {
            "id": "ollama",
            "api_key": "",
            "use_api_key": False,
            "base_url": "http://127.0.0.1:11434/v1",
            "override_base_url": True,
            "models": [{"name": "llama3.2:latest", "enabled": True}],
        },
        {
            "id": "阿里百炼",
            "api_key": "sk-cn-key",
            "use_api_key": True,
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "override_base_url": True,
            "models": [{"name": "qwen3.5-27b", "enabled": True}],
        },
    ]
    sets, keys = build_job_config_sets(
        groups, catalog=catalog, active_provider="阿里百炼"
    )
    assert "models.providers.阿里百炼.type=openai_compat" in sets
    assert (
        "models.providers.阿里百炼.base_url=https://dashscope.aliyuncs.com/compatible-mode/v1"
        in sets
    )
    # Non-active ollama group must not clobber the active remap.
    assert not any(s.startswith("models.aliases.") and "llama3.2" in s for s in sets)
    assert "models.aliases.small.provider=阿里百炼" in sets
    assert "models.aliases.small.model=qwen3.5-27b" in sets
    assert "models.aliases.mid.provider=阿里百炼" in sets
    assert "models.aliases.mid.model=qwen3.5-27b" in sets
    assert keys == {"阿里百炼": "sk-cn-key"}
