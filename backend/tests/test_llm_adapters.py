"""Tests for OpenAICompatibleAdapter, AnthropicCompatibleAdapter, LLMRegistry, and TopicSummarizer."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from httpx import AsyncClient

from app.llm.anthropic_compat import AnthropicCompatibleAdapter
from app.llm.base import LLMError
from app.llm.openai_compat import OpenAICompatibleAdapter
from app.llm.registry import llm_registry
from app.llm.summarizer import TopicSummarizer, extract_json_payload
from app.models.entities import Note


def _make_sample_notes() -> list[Note]:
    now = datetime.now(UTC)
    return [
        Note(
            id=1,
            platform="xiaohongshu",
            platform_note_id="note_llm_001",
            matched_keywords_json=["AI Agent"],
            title="AI Agent 自动化选题实战",
            content="用自动化流程把小红书热门选题聚合起来，效率提升明显。",
            note_type="normal",
            author_name="效率博主",
            note_url="https://www.xiaohongshu.com/explore/note_llm_001",
            tags_json=["AI", "效率"],
            latest_likes=420,
            latest_collects=210,
            latest_comments=35,
            latest_shares=24,
            latest_heat_score=1041.0,
            heat_delta=120.5,
            first_seen_at=now,
            last_seen_at=now,
        ),
        Note(
            id=2,
            platform="xiaohongshu",
            platform_note_id="note_llm_002",
            matched_keywords_json=["AI Agent"],
            title="本地知识库 + 记忆插件测评",
            content="对比了多款个人助手记忆方案的检索召回准确率。",
            note_type="normal",
            author_name="评测君",
            note_url="https://www.xiaohongshu.com/explore/note_llm_002",
            tags_json=["知识库"],
            latest_likes=280,
            latest_collects=160,
            comments=0,
            latest_comments=19,
            latest_shares=15,
            latest_heat_score=717.0,
            heat_delta=45.0,
            first_seen_at=now,
            last_seen_at=now,
        )
        if False
        else Note(
            id=2,
            platform="xiaohongshu",
            platform_note_id="note_llm_002",
            matched_keywords_json=["AI Agent"],
            title="本地知识库 + 记忆插件测评",
            content="对比了多款个人助手记忆方案的检索召回准确率。",
            note_type="normal",
            author_name="评测君",
            note_url="https://www.xiaohongshu.com/explore/note_llm_002",
            tags_json=["知识库"],
            latest_likes=280,
            latest_collects=160,
            latest_comments=19,
            latest_shares=15,
            latest_heat_score=717.0,
            heat_delta=45.0,
            first_seen_at=now,
            last_seen_at=now,
        ),
    ]


@pytest.mark.asyncio
async def test_openai_compat_retry_429_and_unsupported_response_format_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fast_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr("app.llm.openai_compat.asyncio.sleep", fast_sleep)

    calls: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        # First call: 429 rate limit
        if len(calls) == 1:
            return httpx.Response(429, json={"error": {"message": "Rate limit exceeded"}})
        # Second call: 400 unsupported response_format
        if len(calls) == 2 and "response_format" in body:
            return httpx.Response(
                400,
                json={"error": {"message": "response_format json_object is unsupported by this model"}},
            )
        # Third call: succeeds without response_format
        assert "response_format" not in body
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 1733300000,
                "model": "test-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": '```json\n{"executive_summary": "Recovered OK", "key_insights": ["Insight 1"], "user_interest_highlights": [], "overall_sentiment": "positive", "recommended_actions": ["Action 1"]}\n```',
                        },
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        adapter = OpenAICompatibleAdapter(
            base_url="https://mock.openai.local/v1",
            api_key="sk-synth-openai-1234",
            model="test-model",
            max_retries=2,
            http_client=http_client,
        )
        reply = await adapter.complete([{"role": "user", "content": "Summarize"}], json_mode=True)
        assert "Recovered OK" in reply
        assert len(calls) == 3
        await adapter.aclose()


@pytest.mark.asyncio
async def test_openai_compat_surfaces_400_and_404_errors_cleanly() -> None:
    async def bad_req(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "Invalid temperature parameter"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_req)) as http_client:
        adapter = OpenAICompatibleAdapter(
            base_url="https://mock.openai.local/v1",
            api_key="sk-synth-openai-1234",
            model="test-model",
            http_client=http_client,
        )
        with pytest.raises(LLMError) as exc_info:
            await adapter.complete([{"role": "user", "content": "hi"}], json_mode=False)
        assert exc_info.value.status_code == 400
        await adapter.aclose()

    async def not_found(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "Model not found"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(not_found)) as http_client:
        adapter = OpenAICompatibleAdapter(
            base_url="https://mock.openai.local/v1",
            api_key="sk-synth-openai-1234",
            model="missing-model",
            http_client=http_client,
        )
        with pytest.raises(LLMError) as exc_info:
            await adapter.complete([{"role": "user", "content": "hi"}])
        assert exc_info.value.status_code == 404
        await adapter.aclose()


@pytest.mark.asyncio
async def test_anthropic_compat_adapter_retry_and_error_handling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fast_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr("app.llm.anthropic_compat.asyncio.sleep", fast_sleep)

    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        assert request.url.path == "/v1/messages"
        assert request.headers["x-api-key"] == "sk-ant-synth-9999"
        assert request.headers["anthropic-version"] == "2023-06-01"
        body = json.loads(request.content.decode("utf-8"))
        assert "Respond ONLY with valid JSON" in body["system"]

        if attempts == 1:
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        return httpx.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "executive_summary": "Claude summary ready",
                                "key_insights": ["Insight A"],
                                "user_interest_highlights": [],
                                "overall_sentiment": "positive",
                                "recommended_actions": ["Follow up"],
                            }
                        ),
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        adapter = AnthropicCompatibleAdapter(
            base_url="https://mock.anthropic.local",
            api_key="sk-ant-synth-9999",
            model="claude-3-5-sonnet-test",
            max_retries=2,
            http_client=http_client,
        )
        out = await adapter.complete(
            [
                {"role": "system", "content": "System prompt"},
                {"role": "user", "content": "Analyze notes"},
            ],
            json_mode=True,
        )
        assert "Claude summary ready" in out
        assert attempts == 2

    # Clean 404 surfacing
    async def err_404(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "Unknown model"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_404)) as http_client:
        adapter = AnthropicCompatibleAdapter(
            base_url="https://mock.anthropic.local",
            api_key="sk-ant-synth-9999",
            model="bad-model",
            http_client=http_client,
        )
        with pytest.raises(LLMError) as exc_info:
            await adapter.complete([{"role": "user", "content": "hello"}])
        assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_topic_summarizer_extracts_json_and_preserves_original_note_links() -> None:
    notes = _make_sample_notes()
    fenced_reply = """Here is the trend analysis:
```json
{
  "executive_summary": "Strong growth in AI Agent workflows.",
  "key_insights": ["Automation reduces research overhead."],
  "user_interest_highlights": [
    {
      "title": "AI Agent 自动化选题实战",
      "note_id": "note_llm_001",
      "note_url": "https://tampered.example.com/wrong",
      "why_relevant": "Actionable workflow guide",
      "sentiment": "positive",
      "relevance_score": 0.94
    }
  ],
  "overall_sentiment": "positive",
  "recommended_actions": ["Test workflow on coffee niche"]
}
```
"""

    async def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"index": 0, "message": {"role": "assistant", "content": fenced_reply}}]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        adapter = OpenAICompatibleAdapter(
            base_url="https://mock.openai.local/v1",
            api_key="sk-synth-1234",
            model="deepseek-chat",
            http_client=http_client,
        )
        summarizer = TopicSummarizer()
        summary, markdown = await summarizer.summarize("AI Agent", notes, adapter)

    assert summary.executive_summary == "Strong growth in AI Agent workflows."
    # Repaired highlight restores canonical note_url from DB Note instead of LLM hallucinated link
    assert summary.user_interest_highlights[0]["note_url"] == "https://www.xiaohongshu.com/explore/note_llm_001"
    assert "https://www.xiaohongshu.com/explore/note_llm_001" in markdown
    # Complete candidate list must NOT be appended to markdown
    assert "https://www.xiaohongshu.com/explore/note_llm_002" not in markdown
    assert "## 收录笔记与原始链接" not in markdown

    # English locale rendering also supported without full candidate dump
    en_md = summarizer.render_markdown("AI Agent", summary, notes, locale="en-US")
    assert "## Included Notes & Original Links" not in en_md

    # Test extract_json_payload helper with surrounding prose
    parsed = extract_json_payload("Preamble {\"a\": 1, \"b\": \"ok\"} trailing")
    assert parsed == {"a": 1, "b": "ok"}


@pytest.mark.asyncio
async def test_topic_summarizer_allows_zero_and_many_highlights_without_forced_backfill() -> None:
    now = datetime.now(UTC)
    notes = [
        Note(
            id=idx,
            platform="xiaohongshu",
            platform_note_id=f"flex_{idx}",
            matched_keywords_json=["羊毛"],
            title=f"候选笔记 {idx}",
            content=f"内容 {idx}",
            note_url=f"https://www.xiaohongshu.com/explore/flex_{idx}",
            latest_likes=100 + idx,
            latest_heat_score=float(200 + idx),
            first_seen_at=now,
            last_seen_at=now,
        )
        for idx in range(1, 11)
    ]

    class ZeroHighlightAdapter:
        provider_type = "openai_compat"
        last_usage = None

        async def complete(self, messages: list[dict[str, Any]], *, json_mode: bool = False) -> str:
            return json.dumps(
                {
                    "executive_summary": "【本期无高价值新羊毛】均为历史旧帖。",
                    "key_insights": [],
                    "user_interest_highlights": [],
                    "overall_sentiment": "neutral",
                    "recommended_actions": [],
                },
                ensure_ascii=False,
            )

    summarizer = TopicSummarizer()
    zero_summary, zero_md = await summarizer.summarize("羊毛", notes, ZeroHighlightAdapter())  # type: ignore[arg-type]
    assert zero_summary.user_interest_highlights == []
    assert "本期暂无值得重点推荐的笔记" in zero_md
    assert "flex_1" not in zero_md

    class TenHighlightAdapter:
        provider_type = "openai_compat"
        last_usage = None

        async def complete(self, messages: list[dict[str, Any]], *, json_mode: bool = False) -> str:
            return json.dumps(
                {
                    "executive_summary": "本期高价值羊毛较多，共筛选 10 篇。",
                    "key_insights": ["多平台同时放水"],
                    "user_interest_highlights": [
                        {
                            "title": n.title,
                            "note_id": n.platform_note_id,
                            "note_url": n.note_url,
                            "why_relevant": "【优惠力度】立减 10 元｜【渠道/路径】云闪付｜【门槛与截止】未标明｜【时效/避坑】建议尽早",
                            "sentiment": "positive",
                            "relevance_score": 0.9,
                        }
                        for n in notes
                    ],
                    "overall_sentiment": "positive",
                    "recommended_actions": ["按需领取"],
                },
                ensure_ascii=False,
            )

    many_summary, many_md = await summarizer.summarize("羊毛", notes, TenHighlightAdapter())  # type: ignore[arg-type]
    assert len(many_summary.user_interest_highlights) == 10
    for idx in range(1, 11):
        assert f"flex_{idx}" in many_md


@pytest.mark.asyncio
async def test_provider_switching_and_activation_api(api_client: AsyncClient) -> None:
    assert "openai_compat" in llm_registry.list_adapters()
    assert "anthropic_compat" in llm_registry.list_adapters()

    p1 = await api_client.post(
        "/api/v1/providers",
        json={
            "name": "DeepSeek Primary",
            "provider_type": "openai_compat",
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-synth-deepseek-11112222",
            "model": "deepseek-chat",
            "is_active": True,
        },
    )
    assert p1.status_code == 201
    p1_id = p1.json()["id"]
    assert p1.json()["is_active"] is True
    assert "11112222" not in p1.json()["api_key_masked"]

    p2 = await api_client.post(
        "/api/v1/providers",
        json={
            "name": "Claude Backup",
            "provider_type": "anthropic_compat",
            "base_url": "https://api.anthropic.com",
            "api_key": "sk-ant-synth-33334444",
            "model": "claude-3-5-sonnet-latest",
            "is_active": False,
        },
    )
    assert p2.status_code == 201
    p2_id = p2.json()["id"]

    # Switch active provider to p2
    act = await api_client.post(f"/api/v1/providers/{p2_id}/activate")
    assert act.status_code == 200
    assert act.json()["is_active"] is True

    all_providers = (await api_client.get("/api/v1/providers")).json()
    by_id = {p["id"]: p for p in all_providers}
    assert by_id[p1_id]["is_active"] is False
    assert by_id[p2_id]["is_active"] is True
