"""parse.models mode helpers: off | auto | on."""

from __future__ import annotations

from typing import Any

from contractpack.config import Config, ModelsMode, normalize_models_mode

__all__ = [
    "ModelsMode",
    "has_usable_model_stack",
    "models_allowed",
    "models_mode",
]


def models_mode(cfg: Config) -> ModelsMode:
    """Return normalized models mode from config."""
    return normalize_models_mode(cfg.parse.models)


def has_usable_model_stack(cfg: Config, *, gateway: Any | None = None) -> bool:
    """True when a non-fake provider exists, or a gateway was injected (tests).

    Default config ships a ``fake`` provider for unit tests; ``auto`` must not
    treat that as a production model stack.
    """
    if gateway is not None:
        return True
    return any(p.type != "fake" for p in cfg.models.providers.values())


def models_allowed(cfg: Config, *, gateway: Any | None = None) -> bool:
    """Whether this run may use the model stack at all."""
    mode = models_mode(cfg)
    if mode == "off":
        return False
    if mode == "on":
        return True
    return has_usable_model_stack(cfg, gateway=gateway)
