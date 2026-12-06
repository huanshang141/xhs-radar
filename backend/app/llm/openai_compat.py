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
        self.last_usage: dict[str, int] | None = None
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

    @staticmethod
    def _serialize_openai_messages(
        messages: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], bool]:
        serialized: list[dict[str, Any]] = []
        has_images = False
        for msg in messages:
            role = str(msg.get("role", "user"))
            content = msg.get("content", "")
            if isinstance(content, list):
                parts: list[dict[str, Any]] = []
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    btype = block.get("type")
                    if btype == "text":
                        parts.append({"type": "text", "text": str(block.get("text", ""))})
                    elif btype == "image_base64":
                        mime = str(block.get("mime_type") or "image/webp")
                        b64 = str(block.get("data") or "")
                        if b64:
                            has_images = True
                            parts.append(
                                {
                                    "type": "image_url",
                                    "image_url": {"url": f"data:{mime};base64,{b64}"},
                                }
                            )
                serialized.append({"role": role, "content": parts or ""})
            else:
                serialized.append({"role": role, "content": str(content)})
        return serialized, has_images

    async def _create_completion(
        self,
        messages: list[dict[str, Any]],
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
        usage = getattr(response, "usage", None)
        if usage is not None:
            prompt_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
            completion_tok = int(getattr(usage, "completion_tokens", 0) or 0)
            total_tok = int(getattr(usage, "total_tokens", 0) or (prompt_tok + completion_tok))
            self.last_usage = {
                "prompt_tokens": prompt_tok,
                "completion_tokens": completion_tok,
                "total_tokens": total_tok,
            }
        choices = getattr(response, "choices", None) or []
        if not choices:
            raise LLMError("LLM returned empty choices")
        content = getattr(choices[0].message, "content", None)
        if not content or not str(content).strip():
            raise LLMError("LLM returned empty message content")
        return str(content)

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        json_mode: bool = False,
    ) -> str:
        self.last_usage = None
        serialized_messages, has_images = self._serialize_openai_messages(messages)
        use_json_format = json_mode
        attempt = 0

        while True:
            try:
                return await self._create_completion(
                    serialized_messages, use_json_format=use_json_format
                )
            except BadRequestError as exc:
                msg = str(exc)
                msg_lower = msg.lower()
                if has_images and any(
                    tok in msg_lower
                    for tok in (
                        "image_url",
                        "vision",
                        "multimodal",
                        "unknown variant",
                        "expected a string",
                        "does not support image",
                        "image input",
                    )
                ):
                    raise LLMError(
                        "当前激活模型不支持图片输入，请在生成报告时取消勾选「附带笔记原图」或切换支持视觉的多模态模型。"
                        f"原始错误：{msg}",
                        status_code=400,
                    ) from exc
                # Auto-retry once without response_format if custom OpenAI-compatible server rejects it
                if use_json_format and (
                    "response_format" in msg_lower
                    or "json_object" in msg_lower
                    or "unsupported" in msg_lower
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
