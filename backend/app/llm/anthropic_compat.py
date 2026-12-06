"""Anthropic-compatible Messages API adapter using httpx.AsyncClient."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from app.llm.base import LLMError, LLMProviderAdapter


class AnthropicCompatibleAdapter(LLMProviderAdapter):
    """Adapter for Anthropic Claude and Anthropic-compatible `/v1/messages` endpoints."""

    provider_type = "anthropic_compat"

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
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.max_retries = max_retries
        self._external_client = http_client
        self.last_usage: dict[str, int] | None = None

    def _messages_url(self) -> str:
        if self.base_url.endswith("/v1/messages"):
            return self.base_url
        if self.base_url.endswith("/v1"):
            return f"{self.base_url}/messages"
        return f"{self.base_url}/v1/messages"

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        json_mode: bool = False,
    ) -> str:
        self.last_usage = None
        system_parts: list[str] = []
        chat_messages: list[dict[str, Any]] = []
        has_images = False
        for msg in messages:
            role = str(msg.get("role", "user"))
            content = msg.get("content", "")
            if role == "system":
                system_parts.append(str(content))
            elif isinstance(content, list):
                blocks: list[dict[str, Any]] = []
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    btype = block.get("type")
                    if btype == "text":
                        blocks.append({"type": "text", "text": str(block.get("text", ""))})
                    elif btype == "image_base64":
                        mime = str(block.get("mime_type") or "image/webp")
                        b64 = str(block.get("data") or "")
                        if b64:
                            has_images = True
                            blocks.append(
                                {
                                    "type": "image",
                                    "source": {
                                        "type": "base64",
                                        "media_type": mime,
                                        "data": b64,
                                    },
                                }
                            )
                chat_messages.append({"role": role, "content": blocks or ""})
            else:
                chat_messages.append({"role": role, "content": str(content)})

        if json_mode:
            system_parts.append("Respond ONLY with valid JSON.")

        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "messages": chat_messages or [{"role": "user", "content": ""}],
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

        url = self._messages_url()
        attempt = 0

        async def _post(client: httpx.AsyncClient) -> httpx.Response:
            return await client.post(url, json=payload, headers=headers)

        while True:
            try:
                if self._external_client is not None:
                    resp = await _post(self._external_client)
                else:
                    async with httpx.AsyncClient(timeout=self.timeout) as client:
                        resp = await _post(client)
            except (httpx.TimeoutException, httpx.RequestError) as exc:
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    attempt += 1
                    continue
                raise LLMError(f"Anthropic request error: {exc}") from exc

            if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                await asyncio.sleep(0.5 * (2**attempt))
                attempt += 1
                continue

            if resp.status_code in (400, 401, 403, 404, 429) or resp.status_code >= 500:
                if resp.status_code == 400 and has_images:
                    low = resp.text.lower()
                    if any(
                        tok in low
                        for tok in ("image", "vision", "multimodal", "media_type", "unsupported")
                    ):
                        raise LLMError(
                            "当前激活模型不支持图片输入，请在生成报告时取消勾选「附带笔记原图」或切换支持视觉的多模态模型。"
                            f"原始错误：{resp.text[:300]}",
                            status_code=400,
                        )
                raise LLMError(
                    f"Anthropic API error ({resp.status_code}): {resp.text[:400]}",
                    status_code=resp.status_code,
                )

            resp.raise_for_status()
            data = resp.json()
            usage = data.get("usage")
            if isinstance(usage, dict):
                in_tok = int(usage.get("input_tokens") or 0)
                out_tok = int(usage.get("output_tokens") or 0)
                self.last_usage = {
                    "prompt_tokens": in_tok,
                    "completion_tokens": out_tok,
                    "total_tokens": in_tok + out_tok,
                }
            blocks = data.get("content") or []
            text_chunks = [
                str(block.get("text", ""))
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            combined = "".join(text_chunks).strip()
            if not combined:
                raise LLMError("Anthropic API returned empty content")
            return combined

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
