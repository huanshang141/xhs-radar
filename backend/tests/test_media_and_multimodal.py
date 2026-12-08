"""Tests for local image storage, crawler heat-priority detail fetch, note refresh, and multimodal LLM."""

from __future__ import annotations

import base64
import io
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import reset_settings_cache
from app.connectors.base import CredentialContext, NormalizedNote, PlatformConnector
from app.connectors.registry import ConnectorRegistry
from app.llm.anthropic_compat import AnthropicCompatibleAdapter
from app.llm.base import LLMError
from app.llm.openai_compat import OpenAICompatibleAdapter
from app.llm.summarizer import TopicSummarizer
from app.models.entities import LLMProvider, Note, PlatformCredential, Topic
from app.services.crawler import crawl_topic_by_id, reset_crawler_runtime_state
from app.services.media_storage import (
    download_note_images,
    get_media_root,
    prepare_image_for_llm,
    resolve_local_image_path,
)

# Minimal valid 1x1 PNG bytes
PNG_1X1_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
# Minimal valid RIFF/WEBP header + payload
WEBP_SYNTH_BYTES = b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x00\x10\x00\x00\x9d\x01\x2a\x01\x00\x01\x00"


@pytest.mark.asyncio
async def test_download_note_images_headers_magic_bytes_and_caching() -> None:
    seen_headers: list[dict[str, str]] = []

    async def img_handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        path = request.url.path
        if path.endswith("/img1"):
            return httpx.Response(200, content=WEBP_SYNTH_BYTES, headers={"content-type": "image/webp"})
        if path.endswith("/img2"):
            return httpx.Response(200, content=PNG_1X1_BYTES, headers={"content-type": "image/png"})
        if path.endswith("/bad_html"):
            return httpx.Response(200, content=b"<html>403 Forbidden</html>", headers={"content-type": "text/html"})
        return httpx.Response(404)

    urls = [
        "https://sns-webpic-qc.xhscdn.com/img1",
        "https://sns-webpic-qc.xhscdn.com/img2",
        "https://sns-webpic-qc.xhscdn.com/bad_html",
    ]
    async with httpx.AsyncClient(transport=httpx.MockTransport(img_handler)) as client:
        saved = await download_note_images(
            "xiaohongshu",
            "note_media_001",
            urls,
            http_client=client,
        )

    assert len(saved) == 2
    assert saved[0]["mime_type"] == "image/webp"
    assert saved[1]["mime_type"] == "image/png"
    assert resolve_local_image_path(saved[0]["rel_path"]) is not None
    assert resolve_local_image_path(saved[1]["rel_path"]) is not None
    # Traversal paths must always be rejected
    assert resolve_local_image_path("../secret.txt") is None
    assert resolve_local_image_path("/etc/passwd") is None

    # Verify NO cookies sent to CDN and Referer is present
    for hdrs in seen_headers:
        assert "cookie" not in hdrs
        assert hdrs.get("referer") == "https://www.xiaohongshu.com/"

    # Second call with same valid cache skips network calls
    seen_headers.clear()
    async with httpx.AsyncClient(transport=httpx.MockTransport(img_handler)) as client:
        cached = await download_note_images(
            "xiaohongshu",
            "note_media_001",
            urls[:2],
            existing_local_images=saved,
            http_client=client,
        )
    assert len(cached) == 2
    assert seen_headers == []


@pytest.mark.asyncio
async def test_crawler_heat_priority_exact_publish_overwrite_and_note_refresh_api(
    api_client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_crawler_runtime_state()
    now = datetime.now(UTC)
    exact_pub_time = now - timedelta(days=2, hours=4)

    class StubPriorityConnector(PlatformConnector):
        platform_name = "xiaohongshu"

        def __init__(self) -> None:
            self.detail_calls: list[str] = []

        async def verify_auth(self, credential: CredentialContext):  # type: ignore[override]
            raise NotImplementedError

        async def search_notes(
            self,
            keyword: str,
            limit: int,
            credential: CredentialContext,
            *,
            sort: str = "general",
        ) -> list[NormalizedNote]:
            return [
                NormalizedNote(
                    platform="xiaohongshu",
                    platform_note_id="low_heat_note",
                    title="低热度笔记",
                    content="",
                    note_url="https://www.xiaohongshu.com/explore/low_heat_note",
                    xsec_token="tok_low",
                    published_at=now - timedelta(days=2),
                    published_at_is_exact=False,
                    likes=2,
                    matched_keyword=keyword,
                ),
                NormalizedNote(
                    platform="xiaohongshu",
                    platform_note_id="high_heat_note",
                    title="高热度港卡返现",
                    content="",
                    note_url="https://www.xiaohongshu.com/explore/high_heat_note",
                    xsec_token="tok_high",
                    published_at=now - timedelta(days=2),
                    published_at_is_exact=False,
                    likes=500,
                    collects=200,
                    comments=40,
                    matched_keyword=keyword,
                ),
            ]

        async def fetch_note_detail(
            self,
            note_id: str,
            credential: CredentialContext,
            xsec_token: str | None = None,
        ) -> NormalizedNote | None:
            self.detail_calls.append(note_id)
            return NormalizedNote(
                platform="xiaohongshu",
                platform_note_id=note_id,
                title=f"Detail {note_id}",
                content=f"完整正文 {note_id}",
                note_url=f"https://www.xiaohongshu.com/explore/{note_id}",
                xsec_token=xsec_token,
                image_urls=[f"https://sns-webpic-qc.xhscdn.com/{note_id}_0.png"],
                cover_url=f"https://sns-webpic-qc.xhscdn.com/{note_id}_0.png",
                published_at=exact_pub_time,
                published_at_is_exact=True,
                likes=510 if note_id == "high_heat_note" else 5,
                shares=12,
            )

    stub = StubPriorityConnector()
    reg = ConnectorRegistry()
    reg.register(("xiaohongshu", "live_api"), lambda: stub)

    async def fake_download(
        platform: str,
        platform_note_id: str,
        image_urls: list[str],
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        # Write a real temp file via media_storage helper
        from app.services.media_storage import get_media_root

        root = get_media_root()
        d = root / "notes" / platform / platform_note_id
        d.mkdir(parents=True, exist_ok=True)
        p = d / "img_00.png"
        p.write_bytes(PNG_1X1_BYTES)
        return [
            {
                "index": 0,
                "rel_path": p.relative_to(root).as_posix(),
                "mime_type": "image/png",
                "size_bytes": len(PNG_1X1_BYTES),
                "source_url": image_urls[0],
            }
        ]

    monkeypatch.setattr("app.services.crawler.download_note_images", fake_download)

    # Set max_detail_fetches_per_run = 1 via risk-control API
    rc_resp = await api_client.put(
        "/api/v1/settings/risk-control",
        json={
            "enabled": True,
            "keyword_delay_min_sec": 0.0,
            "keyword_delay_max_sec": 0.0,
            "detail_delay_min_sec": 0.0,
            "detail_delay_max_sec": 0.0,
            "max_detail_fetches_per_run": 1,
            "inter_topic_cooldown_sec": 0.0,
            "rate_limit_cooldown_minutes": 60,
            "schedule_jitter_seconds": 0,
            "skip_existing_detail_fetch": True,
        },
    )
    assert rc_resp.status_code == 200

    cred = PlatformCredential(
        name="Synth Cred",
        platform="xiaohongshu",
        auth_type="cookie",
        cookie_str="a1=synth_a1; web_session=synth_ws",
        is_active=True,
        status="valid",
    )
    topic = Topic(
        name="港卡优先级测试",
        platform="xiaohongshu",
        keywords_json=["港卡"],
        connector_mode="live_api",
        max_notes_per_run=10,
        enabled=True,
    )
    db_session.add_all([cred, topic])
    await db_session.commit()
    await db_session.refresh(topic)

    run, new_cnt, _ = await crawl_topic_by_id(db_session, topic.id, registry=reg)
    assert new_cnt == 2
    assert run.status == "partial"
    assert "受风控单次详情上限（1 篇）限制" in (run.error_message or "")
    # High-heat note MUST be picked first despite appearing second in search results
    assert stub.detail_calls == ["high_heat_note"]

    low_note = (
        await db_session.execute(select(Note).where(Note.platform_note_id == "low_heat_note"))
    ).scalar_one()
    high_note = (
        await db_session.execute(select(Note).where(Note.platform_note_id == "high_heat_note"))
    ).scalar_one()
    assert low_note.content == ""
    assert high_note.content == "完整正文 high_heat_note"
    assert abs((high_note.published_at - exact_pub_time).total_seconds()) < 2

    # Now manually refresh low_heat_note via POST /api/v1/notes/{id}/refresh
    from app.connectors import default_connector_registry

    monkeypatch.setattr(default_connector_registry, "get", lambda p, m: stub)
    refresh_resp = await api_client.post(f"/api/v1/notes/{low_note.id}/refresh")
    assert refresh_resp.status_code == 200
    refreshed = refresh_resp.json()["note"]
    assert refreshed["content"] == "完整正文 low_heat_note"
    assert len(refreshed["local_images"]) == 1
    img_url = refreshed["local_images"][0]["url"]

    # Serve local image via GET /api/v1/notes/{id}/images/0
    img_resp = await api_client.get(img_url)
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"].startswith("image/png")
    assert img_resp.content == PNG_1X1_BYTES

    bad_img_resp = await api_client.get(f"/api/v1/notes/{low_note.id}/images/99")
    assert bad_img_resp.status_code == 404


@pytest.mark.asyncio
async def test_multimodal_adapters_usage_and_report_generation(
    api_client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_settings_cache()

    # 1. Test OpenAICompatibleAdapter multimodal serialization & vision-unsupported error
    captured_openai_bodies: list[dict[str, Any]] = []

    async def openai_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_openai_bodies.append(body)
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-mm",
                "object": "chat.completion",
                "created": 1733300000,
                "model": "gpt-4o-mini",
                "usage": {
                    "prompt_tokens": 1200,
                    "completion_tokens": 250,
                    "total_tokens": 1450,
                },
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "executive_summary": "包含原图海报规则的摘要。",
                                    "key_insights": ["海报显示消费满 5000 返 225"],
                                    "user_interest_highlights": [
                                        {
                                            "title": "汇丰加码活动",
                                            "note_id": "mm_note_1",
                                            "note_url": "https://www.xiaohongshu.com/explore/mm_note_1",
                                            "why_relevant": "返现门槛明确",
                                            "sentiment": "positive",
                                            "relevance_score": 0.95,
                                        }
                                    ],
                                    "overall_sentiment": "positive",
                                    "recommended_actions": ["到港网点打卡"],
                                },
                                ensure_ascii=False,
                            ),
                        },
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(openai_handler)) as http_client:
        adapter = OpenAICompatibleAdapter(
            base_url="https://mock.openai.local/v1",
            api_key="sk-synth-mm",
            model="gpt-4o-mini",
            http_client=http_client,
        )
        reply = await adapter.complete(
            [
                {"role": "system", "content": "sys"},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Analyze image"},
                        {"type": "image_base64", "mime_type": "image/png", "data": "AAAA"},
                    ],
                },
            ],
            json_mode=True,
        )
        assert "海报" in reply
        assert adapter.last_usage == {
            "prompt_tokens": 1200,
            "completion_tokens": 250,
            "total_tokens": 1450,
        }
        sent_content = captured_openai_bodies[0]["messages"][1]["content"]
        assert sent_content[1]["type"] == "image_url"
        assert sent_content[1]["image_url"]["url"] == "data:image/png;base64,AAAA"
        await adapter.aclose()

    # Vision unsupported 400 -> clear Chinese error
    async def openai_no_vision(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"message": "This model does not support image_url input"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(openai_no_vision)) as http_client:
        adapter = OpenAICompatibleAdapter(
            base_url="https://mock.openai.local/v1",
            api_key="sk-synth-mm",
            model="deepseek-chat",
            http_client=http_client,
        )
        with pytest.raises(LLMError) as exc_info:
            await adapter.complete(
                [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "hi"},
                            {"type": "image_base64", "mime_type": "image/png", "data": "AAAA"},
                        ],
                    }
                ]
            )
        assert "不支持图片输入" in str(exc_info.value)
        await adapter.aclose()

    # 2. Test AnthropicCompatibleAdapter multimodal serialization & usage
    captured_ant_bodies: list[dict[str, Any]] = []

    async def ant_handler(request: httpx.Request) -> httpx.Response:
        captured_ant_bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "id": "msg_mm",
                "type": "message",
                "role": "assistant",
                "usage": {"input_tokens": 900, "output_tokens": 180},
                "content": [{"type": "text", "text": "OK"}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(ant_handler)) as http_client:
        ant = AnthropicCompatibleAdapter(
            base_url="https://mock.anthropic.local",
            api_key="sk-ant-synth",
            model="claude-3-5-sonnet",
            http_client=http_client,
        )
        await ant.complete(
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Check"},
                        {"type": "image_base64", "mime_type": "image/webp", "data": "BBBB"},
                    ],
                }
            ]
        )
        assert ant.last_usage == {
            "prompt_tokens": 900,
            "completion_tokens": 180,
            "total_tokens": 1080,
        }
        ant_blocks = captured_ant_bodies[0]["messages"][0]["content"]
        assert ant_blocks[1] == {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/webp", "data": "BBBB"},
        }

    # 3. End-to-end report generation with include_images=True & local image file
    from app.services.media_storage import get_media_root

    root = get_media_root()
    img_dir = root / "notes" / "xiaohongshu" / "mm_note_1"
    img_dir.mkdir(parents=True, exist_ok=True)
    img_path = img_dir / "img_00.png"
    img_path.write_bytes(PNG_1X1_BYTES)
    rel_path = img_path.relative_to(root).as_posix()

    now = datetime.now(UTC)
    db_session.add(
        Note(
            platform="xiaohongshu",
            platform_note_id="mm_note_1",
            title="汇丰加码活动",
            content="正文提示看图",
            note_url="https://www.xiaohongshu.com/explore/mm_note_1",
            local_images_json=[
                {
                    "index": 0,
                    "rel_path": rel_path,
                    "mime_type": "image/png",
                    "size_bytes": len(PNG_1X1_BYTES),
                }
            ],
            first_seen_at=now,
            last_seen_at=now,
        )
    )
    db_session.add(
        LLMProvider(
            name="Vision Provider",
            provider_type="openai_compat",
            base_url="https://mock.openai.local/v1",
            api_key="sk-synth-mm",
            model="gpt-4o-mini",
            is_active=True,
        )
    )
    await db_session.commit()

    from app.llm.registry import llm_registry

    monkeypatch.setattr(
        llm_registry,
        "create",
        lambda *args, **kwargs: OpenAICompatibleAdapter(
            base_url="https://mock.openai.local/v1",
            api_key="sk-synth-mm",
            model="gpt-4o-mini",
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(openai_handler)),
        ),
    )

    rep_resp = await api_client.post(
        "/api/v1/reports/generate",
        json={"days": 7, "include_images": True, "dry_run": True},
    )
    assert rep_resp.status_code == 201
    meta = rep_resp.json()["structured_json"]["analysis_meta"]
    assert meta["include_images_requested"] is True
    assert meta["images_sent_count"] == 1
    assert meta["images_resized_count"] == 0
    assert meta["images_total_bytes"] == len(PNG_1X1_BYTES)
    assert meta["notes_with_images_count"] == 1
    assert meta["llm_usage"]["total_tokens"] == 1450


def _make_pil_bytes(width: int, height: int, fmt: str) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=(120, 180, 220))
    img.save(buf, format=fmt)
    return buf.getvalue()


def test_prepare_image_for_llm_downscales_oversized_and_preserves_valid() -> None:
    reset_settings_cache()

    # 1. Tall image (1080 x 9555 WebP — exact production failure) -> (463, 4096)
    tall_bytes = _make_pil_bytes(1080, 9555, "WEBP")
    tall_res = prepare_image_for_llm(tall_bytes, "image/webp", max_dimension=4096)
    assert tall_res is not None
    out_bytes, out_mime, was_resized = tall_res
    assert was_resized is True
    assert out_mime == "image/webp"
    with Image.open(io.BytesIO(out_bytes)) as out_img:
        assert out_img.size == (463, 4096)

    # 2. Wide image (6000 x 2000 JPEG) -> (4096, 1365)
    wide_bytes = _make_pil_bytes(6000, 2000, "JPEG")
    wide_res = prepare_image_for_llm(wide_bytes, "image/jpeg", max_dimension=4096)
    assert wide_res is not None
    w_bytes, w_mime, w_resized = wide_res
    assert w_resized is True
    assert w_mime == "image/jpeg"
    with Image.open(io.BytesIO(w_bytes)) as w_img:
        assert w_img.size == (4096, 1365)

    # 3. Image within limits (4096 x 2000 PNG and 1x1 PNG) -> untouched original bytes
    ok_bytes = _make_pil_bytes(4096, 2000, "PNG")
    ok_res = prepare_image_for_llm(ok_bytes, "image/png", max_dimension=4096)
    assert ok_res == (ok_bytes, "image/png", False)
    assert prepare_image_for_llm(PNG_1X1_BYTES, "image/png", max_dimension=4096) == (
        PNG_1X1_BYTES,
        "image/png",
        False,
    )

    # 4. Corrupt / non-image bytes -> None
    assert prepare_image_for_llm(b"not an image at all", "image/webp") is None
    assert prepare_image_for_llm(b"", "image/png") is None


def test_summarizer_resizes_oversized_and_skips_corrupt_images() -> None:
    reset_settings_cache()
    root = get_media_root()
    note_dir = root / "notes" / "xiaohongshu" / "oversized_note_1"
    note_dir.mkdir(parents=True, exist_ok=True)

    oversized_path = note_dir / "img_00.webp"
    oversized_path.write_bytes(_make_pil_bytes(1080, 9555, "WEBP"))
    corrupt_path = note_dir / "img_01.webp"
    corrupt_path.write_bytes(b"corrupt-payload")
    valid_path = note_dir / "img_02.png"
    valid_path.write_bytes(PNG_1X1_BYTES)

    now = datetime.now(UTC)
    note = Note(
        platform="xiaohongshu",
        platform_note_id="oversized_note_1",
        title="超长图测试",
        content="正文",
        note_url="https://www.xiaohongshu.com/explore/oversized_note_1",
        local_images_json=[
            {"index": 0, "rel_path": oversized_path.relative_to(root).as_posix(), "mime_type": "image/webp"},
            {"index": 1, "rel_path": corrupt_path.relative_to(root).as_posix(), "mime_type": "image/webp"},
            {"index": 2, "rel_path": valid_path.relative_to(root).as_posix(), "mime_type": "image/png"},
        ],
        first_seen_at=now,
        last_seen_at=now,
    )

    summarizer = TopicSummarizer()
    messages = summarizer.build_messages("测试主题", [note], include_images=True)
    assert summarizer.last_analysis_meta["images_sent_count"] == 2
    assert summarizer.last_analysis_meta["images_resized_count"] == 1
    assert summarizer.last_analysis_meta["notes_with_images_count"] == 1

    user_blocks = messages[1]["content"]
    img_blocks = [b for b in user_blocks if isinstance(b, dict) and b.get("type") == "image_base64"]
    assert len(img_blocks) == 2

    decoded_first = base64.b64decode(img_blocks[0]["data"])
    with Image.open(io.BytesIO(decoded_first)) as img0:
        assert max(img0.size) <= 4096
        assert img0.size == (463, 4096)

    assert base64.b64decode(img_blocks[1]["data"]) == PNG_1X1_BYTES


@pytest.mark.asyncio
async def test_get_note_by_platform_id_endpoint(
    api_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    db_session.add(
        Note(
            platform="xiaohongshu",
            platform_note_id="platform_lookup_123",
            title="站内预览测试",
            content="缓存正文",
            note_url="https://www.xiaohongshu.com/explore/platform_lookup_123",
            first_seen_at=now,
            last_seen_at=now,
        )
    )
    await db_session.commit()

    ok_resp = await api_client.get("/api/v1/notes/by-platform/platform_lookup_123")
    assert ok_resp.status_code == 200
    assert ok_resp.json()["note"]["title"] == "站内预览测试"

    miss_resp = await api_client.get("/api/v1/notes/by-platform/nonexistent_999")
    assert miss_resp.status_code == 404
