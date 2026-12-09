"""Build a ModelGateway from Config providers/aliases."""

from __future__ import annotations

from typing import Any

from contractpack.config import Config
from contractpack.errors import ReasonCode, RejectError
from contractpack.models.adapters.fake import FakeAdapter
from contractpack.models.adapters.openai_compat import OpenAICompatAdapter
from contractpack.models.gateway import Capabilities, ModelGateway, ModelRequest, ModelResult


class RoutingGateway:
    """Dispatch invoke() by request.alias → provider type."""

    def __init__(self, adapters: dict[str, Any], alias_to_provider: dict[str, str]) -> None:
        self.adapters = adapters
        self.alias_to_provider = alias_to_provider

    def invoke(self, req: ModelRequest) -> ModelResult:
        provider = self.alias_to_provider.get(req.alias)
        if provider is None:
            raise RejectError(ReasonCode.CONFIG_INVALID, f"unknown model alias: {req.alias}")
        adapter = self.adapters.get(provider)
        if adapter is None:
            raise RejectError(
                ReasonCode.CONFIG_INVALID,
                f"alias {req.alias} points to missing provider: {provider}",
            )
        return adapter.invoke(req)

    def capabilities(self, alias: str) -> Capabilities:
        provider = self.alias_to_provider.get(alias)
        if provider is None:
            raise RejectError(ReasonCode.CONFIG_INVALID, f"unknown model alias: {alias}")
        adapter = self.adapters.get(provider)
        if adapter is None:
            raise RejectError(
                ReasonCode.CONFIG_INVALID,
                f"alias {alias} points to missing provider: {provider}",
            )
        return adapter.capabilities(alias)

    def health(self) -> bool:
        return all(getattr(a, "health", lambda: True)() for a in self.adapters.values())


def build_gateway(cfg: Config) -> ModelGateway:
    adapters: dict[str, Any] = {}
    for name, prov in cfg.models.providers.items():
        if prov.type == "fake":
            adapters[name] = FakeAdapter()
        elif prov.type == "openai_compat":
            if not prov.base_url:
                raise RejectError(
                    ReasonCode.CONFIG_INVALID,
                    f"models.providers.{name}.base_url required for openai_compat",
                )
            adapters[name] = OpenAICompatAdapter(
                base_url=prov.base_url,
                api_key_env=prov.api_key_env,
                api_key=prov.api_key,
                timeout_s=float(prov.timeout_s or cfg.models.timeout_s),
            )
        elif prov.type == "llama_cpp":
            raise RejectError(
                ReasonCode.NOT_IMPLEMENTED,
                "llama_cpp adapter not enabled yet; use openai_compat server mode",
            )
        else:
            raise RejectError(ReasonCode.CONFIG_INVALID, f"unknown provider type: {prov.type}")

    if not adapters:
        adapters["fake"] = FakeAdapter()

    alias_map = {alias: settings.provider for alias, settings in cfg.models.aliases.items()}
    return RoutingGateway(adapters, alias_map)
