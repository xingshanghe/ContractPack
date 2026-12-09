"""parse.models mode normalization and usable-stack gating."""

from __future__ import annotations

from dataclasses import replace

import pytest

from contractpack.config import ConfigError, load_config, normalize_models_mode
from contractpack.errors import ReasonCode
from contractpack.models_mode import has_usable_model_stack, models_allowed, models_mode


def test_normalize_models_mode_accepts_bool_and_strings() -> None:
    assert normalize_models_mode(False) == "off"
    assert normalize_models_mode(True) == "on"
    assert normalize_models_mode("off") == "off"
    assert normalize_models_mode("auto") == "auto"
    assert normalize_models_mode("on") == "on"
    assert normalize_models_mode("false") == "off"
    assert normalize_models_mode("true") == "on"
    assert normalize_models_mode("AUTO") == "auto"


def test_normalize_models_mode_rejects_unknown() -> None:
    with pytest.raises(ConfigError) as exc:
        normalize_models_mode("maybe")
    assert exc.value.reason == ReasonCode.CONFIG_INVALID


def test_default_config_models_mode_is_auto() -> None:
    cfg = load_config()
    assert cfg.parse.models == "auto"
    assert models_mode(cfg) == "auto"


def test_no_model_forces_off() -> None:
    cfg = load_config(no_model=True)
    assert cfg.parse.models == "off"
    assert models_mode(cfg) == "off"


def test_set_parse_models_auto_and_on() -> None:
    assert load_config(sets=["parse.models=auto"]).parse.models == "auto"
    assert load_config(sets=["parse.models=on"]).parse.models == "on"
    assert load_config(sets=["parse.models=true"]).parse.models == "on"
    assert load_config(sets=["parse.models=false"]).parse.models == "off"


def test_fake_only_stack_not_usable_unless_gateway_injected() -> None:
    cfg = load_config(no_model=True)
    # Defaults include fake provider only.
    assert has_usable_model_stack(cfg) is False
    assert has_usable_model_stack(cfg, gateway=object()) is True


def test_non_fake_provider_makes_stack_usable() -> None:
    cfg = load_config(no_model=True)
    providers = dict(cfg.models.providers)
    providers["ollama"] = replace(
        providers["fake"], type="openai_compat", base_url="http://127.0.0.1:11434/v1"
    )
    cfg2 = replace(cfg, models=replace(cfg.models, providers=providers))
    assert has_usable_model_stack(cfg2) is True


def test_models_allowed_by_mode() -> None:
    off = load_config(no_model=True)
    assert models_allowed(off) is False

    on = load_config(sets=["parse.models=on"])
    assert models_allowed(on) is True  # on even with fake-only

    auto = load_config(sets=["parse.models=auto"])
    assert models_allowed(auto) is False  # fake-only
    assert models_allowed(auto, gateway=object()) is True
