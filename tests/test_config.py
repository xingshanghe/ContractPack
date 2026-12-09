"""Config load / validate / identity tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from contractpack.config import ConfigError, identity_fingerprint, load_config
from contractpack.errors import ReasonCode


def test_default_config_loads() -> None:
    cfg = load_config(no_model=True)
    assert cfg.parse.models == "off"
    assert cfg.route.pdf_text_full == 0.80
    assert "fake" in cfg.models.providers


def test_config_unknown_key_rejected(tmp_path: Path) -> None:
    path = tmp_path / "bad.toml"
    path.write_text("[engine]\nmax_bytes = 10\nnot_a_real_key = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_config(path)
    assert exc.value.reason == ReasonCode.CONFIG_UNKNOWN_KEY


def test_config_set_override() -> None:
    cfg = load_config(sets=["route.chars_per_page=2000"], no_model=True)
    assert cfg.route.chars_per_page == 2000


def test_identity_fingerprint_stable() -> None:
    a = load_config(no_model=True)
    b = load_config(no_model=True)
    assert identity_fingerprint(a) == identity_fingerprint(b)
