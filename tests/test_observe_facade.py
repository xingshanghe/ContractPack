"""Observe facade + offline settings / runs discovery."""

from __future__ import annotations

import json
from pathlib import Path

from contractpack.observe import facade as obs_facade
from contractpack.observe.content import search_package
from contractpack.observe.settings_file import load_ui_settings, update_ui_settings


def _pkg() -> dict:
    return {
        "package_id": "pkg_x",
        "package_hash": "a" * 64,
        "document": {"source": "t.docx", "format": "docx", "pages": 1, "quality": {"tier": "A"}},
        "run": {"run_id": "run_x", "model_runs": []},
        "blocks": [],
        "clauses": [
            {
                "key": "1.1",
                "number": "1.1",
                "title": "付款",
                "text": "甲方应支付合同总价的30%",
                "type": "payment",
            }
        ],
        "slots": [{"id": "s1", "clause": "1.1", "name": "payment.ratio", "value": "30%"}],
        "units": [
            {
                "id": "u_1",
                "header": "付款",
                "clauses": ["1.1"],
                "closure": [],
                "closure_status": "closed",
            }
        ],
        "tables": [],
        "relations": [{"from": "1.1", "to": "1.1", "type": "ref", "text": "本条"}],
        "ledger": {},
    }


def _write_pkg(tmp: Path) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "contract-package.json").write_text(json.dumps(_pkg(), ensure_ascii=False), encoding="utf-8")
    return tmp


def test_facade_search_matches_content_helper(tmp_path: Path) -> None:
    out = _write_pkg(tmp_path / "run")
    via_facade = obs_facade.search(out, "30%")
    via_direct = search_package(_pkg(), "30%")
    assert via_facade["ok"] is True
    assert via_facade["count"] == len(via_direct)
    assert via_facade["hits"][0]["kind"] in {"clause", "slot"}


def test_facade_content_export_clause_unit(tmp_path: Path) -> None:
    out = _write_pkg(tmp_path / "run")
    listed = obs_facade.content(out, "clauses", limit=10)
    assert listed["ok"] is True
    assert listed["total"] == 1
    exported = obs_facade.export_llm(out, keys=["1.1"])
    assert exported["ok"] is True
    assert "30%" in exported["markdown"]
    clause = obs_facade.clause(out, "1.1")
    assert clause["ok"] is True
    unit = obs_facade.unit(out, "u_1")
    assert unit["ok"] is True
    assert unit["unit"]["clause_texts"]


def test_facade_package_and_runs(tmp_path: Path) -> None:
    root = tmp_path / "output"
    dated = root / "2026-12-08" / "doc" / "abc"
    _write_pkg(dated)
    summary = obs_facade.package_summary(dated)
    assert summary["ok"] is True
    assert summary["package_id"] == "pkg_x"
    runs = obs_facade.runs_list(root)
    assert runs["ok"] is True
    assert any(r["rel"] == "2026-12-08/doc/abc" for r in runs["runs"])


def test_settings_file_provider_urls(tmp_path: Path) -> None:
    out = tmp_path / "output"
    out.mkdir()
    result = update_ui_settings(
        out,
        profile="",
        models_enabled=True,
        provider_urls={"ollama": "http://127.0.0.1:11434/v1"},
    )
    assert result["ok"] is True
    assert result["models_enabled"] is True
    assert result["provider_urls"]["ollama"].endswith("/v1")
    loaded = load_ui_settings(out)
    assert loaded["models_enabled"] is True
    # Clear override
    cleared = update_ui_settings(out, provider_urls={"ollama": ""})
    assert cleared["ok"] is True
    assert "ollama" not in cleared["provider_urls"]


def test_settings_provider_groups_key_masked_and_remote_url(tmp_path: Path) -> None:
    out = tmp_path / "output"
    out.mkdir()
    result = update_ui_settings(
        out,
        models_enabled=True,
        provider_groups=[
            {
                "id": "ollama",
                "api_key": "sk-live-abcdef",
                "use_api_key": True,
                "base_url": "https://api.deepseek.com/v1",
                "override_base_url": True,
                "models": [
                    {"name": "deepseek-chat", "enabled": True},
                    {"name": "custom-model", "enabled": False},
                ],
            }
        ],
    )
    assert result["ok"] is True
    assert result["provider_urls"]["ollama"] == "https://api.deepseek.com/v1"
    # Public payload must not echo plaintext key.
    assert "sk-live" not in json.dumps(result)
    groups = result.get("provider_groups") or []
    assert groups and groups[0]["has_api_key"] is True
    assert groups[0]["api_key_masked"].endswith("cdef")
    providers = result.get("providers") or []
    ollama = next(p for p in providers if p["name"] == "ollama")
    assert ollama["has_api_key"] is True
    assert "api_key" not in ollama or ollama.get("api_key") in (None, "", "***")
    loaded = load_ui_settings(out)
    stored = next(g for g in loaded["provider_groups"] if g["id"] == "ollama")
    assert stored["api_key"] == "sk-live-abcdef"
    # Clear key
    cleared = update_ui_settings(
        out,
        provider_groups=[{"id": "ollama", "api_key": "", "use_api_key": False}],
    )
    assert cleared["ok"] is True
    assert cleared["provider_groups"][0]["has_api_key"] is False


def test_settings_sqlite_seeds_profile_models(tmp_path: Path) -> None:
    out = tmp_path / "output"
    out.mkdir()
    loaded = load_ui_settings(out)
    groups = loaded.get("provider_groups") or []
    assert groups, "expected seeded provider groups in SQLite"
    ollama = next((g for g in groups if g["id"] == "ollama"), None)
    assert ollama is not None
    names = {m["name"] for m in (ollama.get("models") or [])}
    # Both profile TOMLs use provider=ollama with distinct model ids.
    assert "llama3.2:latest" in names or "qwen3:4b" in names
    from contractpack.observe.settings_store import default_settings_db_path

    assert default_settings_db_path(out).is_file()
    payload = update_ui_settings(out, models_enabled=True)
    assert payload["ok"] is True
    assert payload.get("settings_db")


def test_settings_provider_group_create_and_delete(tmp_path: Path) -> None:
    out = tmp_path / "output"
    out.mkdir()
    created = update_ui_settings(
        out,
        models_enabled=True,
        provider_groups=[
            {
                "id": "deepseek",
                "api_key": "sk-ds-1234",
                "use_api_key": True,
                "base_url": "https://api.deepseek.com/v1",
                "override_base_url": True,
                "models": [{"name": "deepseek-chat", "enabled": True}],
            }
        ],
    )
    assert created["ok"] is True
    assert any(g["id"] == "deepseek" for g in created["provider_groups"])
    assert any(p["name"] == "deepseek" for p in created["providers"])
    deleted = update_ui_settings(
        out,
        provider_groups=[{"id": "deepseek", "delete": True}],
    )
    assert deleted["ok"] is True
    assert all(g["id"] != "deepseek" for g in deleted.get("provider_groups") or [])
    assert all(p["name"] != "deepseek" for p in deleted.get("providers") or [])


def test_settings_chinese_provider_in_profile_options(tmp_path: Path) -> None:
    """CJK provider ids save and appear as @provider::model in the left dropdown."""
    out = tmp_path / "output"
    out.mkdir()
    created = update_ui_settings(
        out,
        models_enabled=True,
        provider_groups=[
            {
                "id": "阿里百炼",
                "api_key": "sk-dash-xxxx",
                "use_api_key": True,
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "override_base_url": True,
                "models": [{"name": "qwen3.5-27b", "enabled": True}],
            }
        ],
    )
    assert created["ok"] is True
    assert any(g["id"] == "阿里百炼" for g in created["provider_groups"])
    opts = created.get("profile_options") or []
    ui_opt = next((o for o in opts if o.get("name") == "@阿里百炼::qwen3.5-27b"), None)
    assert ui_opt is not None
    assert ui_opt["group"] == "阿里百炼"
    assert "qwen3.5-27b" in ui_opt["label"]

    selected = update_ui_settings(out, profile="@阿里百炼::qwen3.5-27b")
    assert selected["ok"] is True
    assert selected["profile"] == "@阿里百炼::qwen3.5-27b"
    assert selected["models_enabled"] is True


def test_profile_options_mirror_provider_group_models(tmp_path: Path) -> None:
    """Left dropdown lists every enabled model from right-side provider groups."""
    out = tmp_path / "output"
    out.mkdir()
    # Seed store first, then replace groups with ollama + custom provider.
    update_ui_settings(out, models_enabled=True)
    result = update_ui_settings(
        out,
        models_enabled=True,
        provider_groups=[
            {
                "id": "ollama",
                "models": [
                    {"name": "llama3.2:latest", "enabled": True},
                    {"name": "qwen3:4b", "enabled": True},
                ],
            },
            {
                "id": "alibailian",
                "api_key": "sk-x",
                "use_api_key": True,
                "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "override_base_url": True,
                "models": [{"name": "qwen3.5-27b", "enabled": True}],
            },
        ],
    )
    assert result["ok"] is True
    opts = [o for o in (result.get("profile_options") or []) if o.get("name")]
    groups = {o["group"] for o in opts}
    assert "ollama" in groups
    assert "alibailian" in groups
    assert any(o["name"] == "@alibailian::qwen3.5-27b" for o in opts)
    # Matching TOML profiles keep their names for known provider+model pairs.
    names = {o["name"] for o in opts}
    assert "ollama" in names or any("llama3.2" in o.get("label", "") for o in opts)
    assert "qwen" in names or any("qwen3:4b" in o.get("label", "") for o in opts)


def test_settings_migrate_v3_urls_to_groups(tmp_path: Path) -> None:
    out = tmp_path / "output"
    out.mkdir()
    (out / "_observe_ui.json").write_text(
        json.dumps(
            {
                "version": 3,
                "profile": "",
                "models_enabled": True,
                "provider_urls": {"ollama": "http://127.0.0.1:11434/v1"},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    loaded = load_ui_settings(out)
    assert loaded["provider_urls"]["ollama"].endswith("/v1")
    groups = loaded["provider_groups"]
    assert any(g["id"] == "ollama" and g["override_base_url"] for g in groups)


def _patch_profiles(monkeypatch, names: list[str]) -> None:
    monkeypatch.setattr("contractpack.observe.settings_file.discover_profiles", lambda: list(names))
    monkeypatch.setattr("contractpack.observe.profiles.discover_profiles", lambda: list(names))


def test_load_ui_settings_defaults_to_first_profile(tmp_path: Path, monkeypatch) -> None:
    out = tmp_path / "output"
    out.mkdir()
    _patch_profiles(monkeypatch, ["ollama", "qwen"])
    loaded = load_ui_settings(out)
    assert loaded["profile"] == "ollama"
    assert loaded["models_enabled"] is True


def test_load_ui_settings_migrates_legacy_empty_default(tmp_path: Path, monkeypatch) -> None:
    out = tmp_path / "output"
    out.mkdir()
    _patch_profiles(monkeypatch, ["ollama", "qwen"])
    (out / "_observe_ui.json").write_text(
        '{"profile":"","models_enabled":false,"provider_urls":{}}\n',
        encoding="utf-8",
    )
    loaded = load_ui_settings(out)
    assert loaded["profile"] == "ollama"
    assert loaded["models_enabled"] is True


def test_load_ui_settings_migrates_v2_empty_to_auto_profile(tmp_path: Path, monkeypatch) -> None:
    out = tmp_path / "output"
    out.mkdir()
    _patch_profiles(monkeypatch, ["ollama", "qwen"])
    (out / "_observe_ui.json").write_text(
        '{"version":2,"profile":"","models_enabled":false,"provider_urls":{}}\n',
        encoding="utf-8",
    )
    loaded = load_ui_settings(out)
    assert loaded["profile"] == "ollama"
    assert loaded["models_enabled"] is True


def test_build_profile_options_puts_rules_only_last(monkeypatch) -> None:
    from contractpack.observe.settings_file import build_profile_options

    monkeypatch.setattr(
        "contractpack.observe.settings_file.discover_profiles",
        lambda: ["ollama", "qwen"],
    )
    monkeypatch.setattr(
        "contractpack.observe.profiles.discover_profiles",
        lambda: ["ollama", "qwen"],
    )
    opts = build_profile_options()
    assert opts[-1]["name"] == ""
    assert all(o["name"] for o in opts[:-1])


def test_load_ui_settings_keeps_explicit_rules_only(tmp_path: Path, monkeypatch) -> None:
    out = tmp_path / "output"
    out.mkdir()
    _patch_profiles(monkeypatch, ["ollama", "qwen"])
    update_ui_settings(out, profile="")
    loaded = load_ui_settings(out)
    assert loaded["profile"] == ""
    assert loaded["models_enabled"] is False


def test_load_ui_settings_no_profiles_stays_rules_only(tmp_path: Path, monkeypatch) -> None:
    out = tmp_path / "output"
    out.mkdir()
    _patch_profiles(monkeypatch, [])
    loaded = load_ui_settings(out)
    assert loaded["profile"] == ""
    assert loaded["models_enabled"] is False


def test_update_ui_settings_profile_syncs_models_enabled(tmp_path: Path, monkeypatch) -> None:
    out = tmp_path / "output"
    out.mkdir()
    _patch_profiles(monkeypatch, ["ollama", "qwen"])
    enabled = update_ui_settings(out, profile="qwen")
    assert enabled["ok"] is True
    assert enabled["profile"] == "qwen"
    assert enabled["models_enabled"] is True

    disabled = update_ui_settings(out, profile="")
    assert disabled["ok"] is True
    assert disabled["profile"] == ""
    assert disabled["models_enabled"] is False

    # Explicit models_enabled still wins when provided together with empty profile.
    forced = update_ui_settings(out, profile="", models_enabled=True)
    assert forced["ok"] is True
    assert forced["models_enabled"] is True
