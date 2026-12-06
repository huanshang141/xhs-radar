"""Registry for multi-LLM provider adapter instantiation."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.config import get_settings
from app.llm.anthropic_compat import AnthropicCompatibleAdapter
from app.llm.base import LLMProviderAdapter
from app.llm.openai_compat import OpenAICompatibleAdapter


class LLMRegistry:
    """Factory registry for LLM provider adapters."""

    def __init__(self) -> None:
        self._adapters: dict[str, Callable[..., LLMProviderAdapter]] = {}

    def register(
        self, provider_type: str, factory: Callable[..., LLMProviderAdapter]
    ) -> None:
        self._adapters[provider_type.strip().lower()] = factory

    def create(
        self,
        provider_type: str,
        *,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 2048,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> LLMProviderAdapter:
        key = provider_type.strip().lower()
        factory = self._adapters.get(key)
        if factory is None:
            raise KeyError(f"Unsupported LLM provider_type: {provider_type!r}")
        eff_timeout = timeout if timeout is not None else get_settings().LLM_TIMEOUT_SECONDS
        return factory(
            base_url=base_url,
            api_key=api_key,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=eff_timeout,
            **kwargs,
        )

    def list_adapters(self) -> list[str]:
        return sorted(self._adapters.keys())


llm_registry = LLMRegistry()
llm_registry.register("openai_compat", OpenAICompatibleAdapter)
llm_registry.register("anthropic_compat", AnthropicCompatibleAdapter)
