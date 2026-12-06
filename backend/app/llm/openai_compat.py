"""OpenAI-compatible LLM adapter using the official AsyncOpenAI SDK."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    RateLimitError,
)

from app.llm.base import LLMError, LLMProviderAdapter


class OpenAICompatibleAdapter(LLMProviderAdapter):
    """Adapter for DeepSeek, OpenAI, Moonshot, Qwen, Ollama, vLLM, and OpenAI-compatible APIs."""

    provider_type = "openai_compat"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 2048,
        timeout: float = 60.0,
        max_retries: int = 2,
        http_client: httpx.AsyncClient | None = None,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.max_retries = max_retries
        self._owns_http_client = http_client is None and client is None
        self._http_client = http_client
        self._client = client or AsyncOpenAI(
            base_url=self.base_url,
            api_key=self.api_key,
            timeout=timeout,
            max_retries=0,
            http_client=http_client,
        )

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._client.close()

    async def _create_completion(
        self,
        messages: list[dict[str, str]],
        *,
        use_json_format: bool,
    ) -> str:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if use_json_format:
            kwargs["response_format"] = {"type": "json_object"}

        response = await self._client.chat.completions.create(**kwargs)
        choices = getattr(response, "choices", None) or []
        if not choices:
            raise LLMError("LLM returned empty choices")
        content = getattr(choices[0].message, "content", None)
        if not content or not str(content).strip():
            raise LLMError("LLM returned empty message content")
        return str(content)

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = False,
    ) -> str:
        use_json_format = json_mode
        attempt = 0

        while True:
            try:
                return await self._create_completion(
                    messages, use_json_format=use_json_format
                )
            except BadRequestError as exc:
                msg = str(exc)
                # Auto-retry once without response_format if custom OpenAI-compatible server rejects it
                if use_json_format and (
                    "response_format" in msg.lower()
                    or "json_object" in msg.lower()
                    or "unsupported" in msg.lower()
                ):
                    use_json_format = False
                    continue
                raise LLMError(f"LLM bad request (400): {msg}", status_code=400) from exc
            except AuthenticationError as exc:
                raise LLMError(f"LLM authentication failed (401): {exc}", status_code=401) from exc
            except NotFoundError as exc:
                raise LLMError(f"LLM model or endpoint not found (404): {exc}", status_code=404) from exc
            except RateLimitError as exc:
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    attempt += 1
                    continue
                raise LLMError(f"LLM rate limited (429): {exc}", status_code=429) from exc
            except (APITimeoutError, APIConnectionError) as exc:
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    attempt += 1
                    continue
                raise LLMError(f"LLM connection/timeout error: {exc}") from exc
            except APIStatusError as exc:
                status = getattr(exc, "status_code", None)
                if status is not None and status >= 500 and attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    attempt += 1
                    continue
                raise LLMError(f"LLM API error ({status}): {exc}", status_code=status) from exc

    async def health_check(self) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            reply = await self.complete(
                [{"role": "user", "content": "Reply with 'OK' only."}],
                json_mode=False,
            )
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
            return {
                "ok": True,
                "latency_ms": elapsed_ms,
                "model": self.model,
                "reply_preview": reply.strip()[:120],
                "error": None,
            }
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
            return {
                "ok": False,
                "latency_ms": elapsed_ms,
                "model": self.model,
                "reply_preview": None,
                "error": str(exc),
            }
