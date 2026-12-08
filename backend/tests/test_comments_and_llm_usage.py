"""Tests for hot comments enrichment and LLM token usage analytics."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base import CredentialContext
from app.connectors.xiaohongshu import XiaohongshuConnector
from app.llm.summarizer import TopicSummarizer
from app.models.entities import Note, Report
from app.services.reporting import generate_report


@pytest.mark.asyncio
async def test_xhs_fetch_note_comments_and_prompt_injection() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert "/api/sns/web/v2/comment/page" in str(request.url)
        return httpx.Response(
            200,
            json={
                "success": True,
                "code": 0,
                "data": {
                    "comments": [
                        {
                            "content": "实测已黄，入口没了",
                            "like_count": "128",
                            "create_time": 1796400000000,
                            "user_info": {"nickname": "线报侠"},
                        },
                        {
                            "content": "刚领到 20 元券",
                            "like_count": "35",
                            "create_time": 1796400500000,
                            "user_info": {"nickname": "路人甲"},
                        },
                    ]
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        conn = XiaohongshuConnector(http_client=client)
        comments = await conn.fetch_note_comments(
            "note_c1",
            CredentialContext(cookie_str="a1=test_a1; web_session=test_ws"),
            xsec_token="tok",
            limit=5,
        )

    assert len(comments) == 2
    assert comments[0]["author"] == "线报侠"
    assert comments[0]["likes"] == 128

    now = datetime.now(UTC)
    note = Note(
        platform="xiaohongshu",
        platform_note_id="note_c1",
        title="某银行立减活动",
        content="正文描述",
        note_url="https://www.xiaohongshu.com/explore/note_c1",
        top_comments_json=comments,
        first_seen_at=now,
        last_seen_at=now,
    )
    block = TopicSummarizer().format_notes_block([note])
    assert "热门评论:" in block
    assert "实测已黄，入口没了(赞128)" in block


@pytest.mark.asyncio
async def test_generate_report_include_comments_graceful_on_error(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.now(UTC)
    db_session.add(
        Note(
            platform="xiaohongshu",
            platform_note_id="c_err_1",
            title="活动帖子",
            content="正文内容",
            note_url="https://www.xiaohongshu.com/explore/c_err_1",
            first_seen_at=now,
            last_seen_at=now,
            latest_heat_score=100.0,
        )
    )
    await db_session.commit()

    from app.connectors import default_connector_registry

    monkeypatch.setattr(
        default_connector_registry,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("No live connector")),
    )

    rep = await generate_report(
        db_session,
        days=7,
        include_images=False,
        include_comments=True,
        allow_extractive_fallback=True,
        dry_run=True,
    )
    assert rep.id is not None
    assert rep.structured_json["analysis_meta"]["comments_enriched_notes"] == 0


@pytest.mark.asyncio
async def test_overview_llm_usage_analytics_endpoint(
    api_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    db_session.add_all(
        [
            Report(
                title="R1",
                period_start=now - timedelta(days=1),
                period_end=now,
                llm_provider_name="ds",
                llm_model="deepseek-flash",
                summary_markdown="md1",
                structured_json={
                    "analysis_meta": {
                        "images_sent_count": 4,
                        "images_resized_count": 1,
                        "llm_usage": {
                            "prompt_tokens": 1000,
                            "completion_tokens": 200,
                            "total_tokens": 1200,
                        },
                    }
                },
                note_count=10,
                dispatch_status="dispatched",
                dispatch_log_json=[],
                created_at=now - timedelta(days=1),
            ),
            Report(
                title="R2",
                period_start=now - timedelta(days=1),
                period_end=now,
                llm_provider_name="ds",
                llm_model="deepseek-chat",
                summary_markdown="md2",
                structured_json={
                    "analysis_meta": {
                        "images_sent_count": 0,
                        "images_resized_count": 0,
                        "llm_usage": {
                            "prompt_tokens": 500,
                            "completion_tokens": 100,
                            "total_tokens": 600,
                        },
                    }
                },
                note_count=5,
                dispatch_status="dispatched",
                dispatch_log_json=[],
                created_at=now,
            ),
        ]
    )
    await db_session.commit()

    resp = await api_client.get("/api/v1/overview/llm-usage?days=30")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_reports"] == 2
    assert data["reports_with_usage"] == 2
    assert data["total_prompt_tokens"] == 1500
    assert data["total_completion_tokens"] == 300
    assert data["total_tokens"] == 1800
    assert data["total_images_sent"] == 4
    assert data["total_images_resized"] == 1
    assert len(data["by_model"]) == 2
    assert data["by_model"][0]["model"] == "deepseek-flash"
