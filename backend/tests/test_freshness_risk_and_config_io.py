"""Tests for timely deal freshness filtering, anti-risk-control pacing/cooldown, and config import/export."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import reset_settings_cache
from app.connectors.base import (
    ConnectorRateLimitError,
    CredentialContext,
    NormalizedNote,
    PlatformConnector,
)
from app.connectors.registry import ConnectorRegistry
from app.connectors.xiaohongshu import XiaohongshuConnector, _parse_publish_time_text
from app.llm.summarizer import TopicSummarizer
from app.models.entities import Note, PlatformCredential, ScheduleJob, Topic
from app.services import crawler as crawler_module
from app.services.crawler import crawl_topic_by_id, reset_crawler_runtime_state
from app.services.prompts import PROMPT_PRESETS
from app.services.reporting import select_report_candidates
from app.services.risk_control import clear_cooldown, get_risk_control_settings


def test_parse_publish_time_text_and_corner_tag_fallback() -> None:
    ref = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)  # 14:00 Asia/Shanghai
    assert _parse_publish_time_text("刚刚", now=ref) == ref
    assert _parse_publish_time_text("30分钟前", now=ref) == ref - timedelta(minutes=30)
    assert _parse_publish_time_text("2小时前", now=ref) == ref - timedelta(hours=2)
    assert _parse_publish_time_text("3天前", now=ref) == ref - timedelta(days=3)
    assert _parse_publish_time_text("编辑于 2026-12-01", now=ref) is not None
    assert _parse_publish_time_text("昨天 09:30", now=ref) is not None

    conn = XiaohongshuConnector()
    parsed = conn._parse_search_item(
        {
            "id": "note_corner_1",
            "note_card": {
                "display_title": "香港银行卡返现活动",
                "corner_tag_info": [{"type": "publish_time", "text": "2天前"}],
                "interact_info": {"liked_count": "12"},
                "user": {"user_id": "u1", "nickname": "羊毛君"},
            },
        },
        "港卡",
    )
    assert parsed is not None
    assert parsed.published_at is not None
    assert parsed.published_at > datetime.now(UTC) - timedelta(days=3)


@pytest.mark.asyncio
async def test_xhs_connector_search_sends_requested_sort() -> None:
    captured_payloads: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        if "/api/sns/web/v1/search/notes" in str(request.url):
            captured_payloads.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"success": True, "data": {"items": []}})
        return httpx.Response(404, json={"success": False})

    cred = CredentialContext(cookie_str="a1=test_a1_12345; web_session=test_ws_67890")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        conn = XiaohongshuConnector(http_client=client)
        await conn.search_notes("港卡 羊毛", 10, cred, sort="time_descending")
        await conn.search_notes("港卡 羊毛", 10, cred, sort="invalid_sort_value")

    assert captured_payloads[0]["sort"] == "time_descending"
    assert captured_payloads[1]["sort"] == "general"


@pytest.mark.asyncio
async def test_crawler_round_robin_staleness_db_skip_pacing_and_cooldown(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_crawler_runtime_state()
    now = datetime.now(UTC)

    class StubLiveConnector(PlatformConnector):
        platform_name = "xiaohongshu"

        def __init__(self) -> None:
            self.detail_calls: list[str] = []
            self.trigger_rate_limit = False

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
            if self.trigger_rate_limit:
                raise ConnectorRateLimitError("HTTP 461 captcha triggered")

            if keyword == "港卡":
                return [
                    NormalizedNote(
                        platform="xiaohongshu",
                        platform_note_id="fresh_hk_1",
                        title="今日港卡返现 100 港币",
                        content="",  # Missing content -> needs detail fetch on first run
                        note_url="https://www.xiaohongshu.com/explore/fresh_hk_1",
                        published_at=now - timedelta(hours=5),
                        likes=8,
                        matched_keyword="港卡",
                    ),
                    NormalizedNote(
                        platform="xiaohongshu",
                        platform_note_id="stale_hk_old",
                        title="2024 港卡开户大汇总",
                        content="很老的汇总帖",
                        note_url="https://www.xiaohongshu.com/explore/stale_hk_old",
                        published_at=now - timedelta(days=30),
                        likes=5000,
                        matched_keyword="港卡",
                    ),
                ]
            return [
                NormalizedNote(
                    platform="xiaohongshu",
                    platform_note_id="fresh_topup_1",
                    title="今日话费立减 5 元",
                    content="",
                    note_url="https://www.xiaohongshu.com/explore/fresh_topup_1",
                    published_at=now - timedelta(hours=2),
                    likes=5,
                    matched_keyword="话费",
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
                content=f"详细实操路径 {note_id}",
                note_url=f"https://www.xiaohongshu.com/explore/{note_id}",
                published_at=now - timedelta(hours=2),
                likes=12,
            )

    stub = StubLiveConnector()
    reg = ConnectorRegistry()
    reg.register(("xiaohongshu", "live_api"), lambda: stub)

    cred = PlatformCredential(
        name="Live Cred",
        platform="xiaohongshu",
        auth_type="cookie",
        cookie_str="a1=abc; web_session=xyz",
        is_active=True,
        status="valid",
    )
    topic = Topic(
        name="羊毛监控",
        platform="xiaohongshu",
        keywords_json=["港卡", "话费"],
        connector_mode="live_api",
        max_notes_per_run=2,
        search_sort="time_descending",
        max_note_age_days=3,
        report_sort_by="recent",
        enabled=True,
    )
    db_session.add_all([cred, topic])
    await db_session.commit()
    await db_session.refresh(topic)

    # Enable pacing and record sleeps instead of actually waiting
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setenv("CRAWL_ENABLE_PACING", "true")
    reset_settings_cache()
    monkeypatch.setattr(crawler_module.asyncio, "sleep", fake_sleep)

    # Run 1: both keywords should be fairly interleaved -> 1 from 港卡 + 1 from 话费, stale_hk_old filtered
    run1, new1, _ = await crawl_topic_by_id(db_session, topic.id, registry=reg)
    assert run1.status == "success"
    assert run1.notes_fetched == 2
    assert new1 == 2
    assert set(stub.detail_calls) == {"fresh_hk_1", "fresh_topup_1"}
    # At least 1 keyword delay + 2 detail delays
    assert len(sleeps) >= 3

    # Run 2: smart DB skip should avoid re-fetching detail for already complete notes
    stub.detail_calls.clear()
    sleeps.clear()
    run2, new2, upd2 = await crawl_topic_by_id(db_session, topic.id, registry=reg)
    assert run2.status == "success"
    assert new2 == 0
    assert upd2 == 2
    assert stub.detail_calls == []

    # Run 3: trigger rate limit -> credential marked rate_limited & cooldown activated
    stub.trigger_rate_limit = True
    run3, _, _ = await crawl_topic_by_id(db_session, topic.id, registry=reg)
    assert run3.status == "failed"
    await db_session.refresh(cred)
    assert cred.status == "rate_limited"
    rc_state = await get_risk_control_settings(db_session)
    assert rc_state["cooldown_active"] is True

    # Run 4: blocked immediately by cooldown without calling connector
    stub.trigger_rate_limit = False
    run4, _, _ = await crawl_topic_by_id(db_session, topic.id, registry=reg)
    assert run4.status == "failed"
    assert "冷却保护期" in (run4.error_message or "")

    # Clear cooldown -> crawls work again and auto-recover credential status
    await clear_cooldown(db_session)
    run5, _, _ = await crawl_topic_by_id(db_session, topic.id, registry=reg)
    assert run5.status == "success"
    await db_session.refresh(cred)
    assert cred.status == "valid"
    assert cred.last_error is None


@pytest.mark.asyncio
async def test_reporting_recent_sort_age_filter_and_summarizer_publish_time(
    db_session: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    old_popular = Note(
        platform="xiaohongshu",
        platform_note_id="old_popular",
        title="2024 年度汇总",
        content="老帖子",
        note_url="https://www.xiaohongshu.com/explore/old_popular",
        published_at=now - timedelta(days=20),
        latest_likes=9000,
        latest_heat_score=5000.0,
        first_seen_at=now,
        last_seen_at=now,
    )
    new_deal = Note(
        platform="xiaohongshu",
        platform_note_id="new_deal",
        title="刚刚发布：中银香港返现",
        content="实测有效",
        note_url="https://www.xiaohongshu.com/explore/new_deal",
        published_at=now - timedelta(hours=1),
        latest_likes=3,
        latest_heat_score=5.0,
        first_seen_at=now,
        last_seen_at=now,
    )
    db_session.add_all([old_popular, new_deal])
    await db_session.commit()

    # Recent sort + 3-day age filter excludes old_popular and puts new_deal first
    candidates = await select_report_candidates(
        db_session, days=7, max_note_age_days=3, sort_by="recent"
    )
    assert [c.platform_note_id for c in candidates] == ["new_deal"]

    # Summarizer includes 发布时间 and deal_hunter preset exists
    block = TopicSummarizer().format_notes_block(candidates)
    assert "发布时间:" in block
    assert "首次发现:" in block
    assert any(p["id"] == "deal_hunter" for p in PROMPT_PRESETS)


@pytest.mark.asyncio
async def test_config_export_starter_dry_run_and_import_idempotency(
    api_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    # Seed a secret credential & channel to verify export NEVER leaks secrets
    cred = PlatformCredential(
        name="Secret XHS",
        platform="xiaohongshu",
        auth_type="cookie",
        cookie_str="a1=super_secret_a1; web_session=super_secret_ws",
        is_active=True,
        status="valid",
    )
    db_session.add(cred)
    await db_session.commit()

    # 1. Starter bundle endpoint works and validates
    starter_resp = await api_client.get("/api/v1/settings/export/starter")
    assert starter_resp.status_code == 200
    starter_bundle = starter_resp.json()
    assert starter_bundle["schema_version"] == 1
    assert starter_bundle["includes_secrets"] is False
    assert len(starter_bundle["topics"]) >= 3
    assert len(starter_bundle["schedules"]) >= 3

    # 2. Dry-run does not persist anything
    dry_resp = await api_client.post(
        "/api/v1/settings/import",
        json={
            "bundle": starter_bundle,
            "conflict_strategy": "merge_skip",
            "dry_run": True,
        },
    )
    assert dry_resp.status_code == 200
    dry_data = dry_resp.json()
    assert dry_data["dry_run"] is True
    assert dry_data["summary"]["topics"]["created"] == len(starter_bundle["topics"])
    assert (await db_session.execute(select(Topic))).scalars().all() == []

    # 3. Real import creates topics, schedules (linked by topic_name), prompts, risk_control
    imp_resp = await api_client.post(
        "/api/v1/settings/import",
        json={
            "bundle": starter_bundle,
            "conflict_strategy": "merge_skip",
            "dry_run": False,
        },
    )
    assert imp_resp.status_code == 200
    imp_data = imp_resp.json()
    assert imp_data["dry_run"] is False
    assert imp_data["summary"]["topics"]["created"] == len(starter_bundle["topics"])
    assert imp_data["summary"]["schedules"]["created"] == len(starter_bundle["schedules"])

    db_topics = (await db_session.execute(select(Topic))).scalars().all()
    db_jobs = (await db_session.execute(select(ScheduleJob))).scalars().all()
    assert len(db_topics) == len(starter_bundle["topics"])
    assert len(db_jobs) == len(starter_bundle["schedules"])
    assert all(j.topic_id is not None for j in db_jobs if j.job_type == "crawl")

    # 4. Re-importing with merge_skip is idempotent (all skipped)
    reimp_resp = await api_client.post(
        "/api/v1/settings/import",
        json={
            "bundle": starter_bundle,
            "conflict_strategy": "merge_skip",
            "dry_run": False,
        },
    )
    assert reimp_resp.status_code == 200
    reimp_data = reimp_resp.json()
    assert reimp_data["summary"]["topics"]["created"] == 0
    assert reimp_data["summary"]["topics"]["skipped"] == len(starter_bundle["topics"])
    assert reimp_data["summary"]["schedules"]["created"] == 0

    # 5. Export omits secrets
    exp_resp = await api_client.get("/api/v1/settings/export")
    assert exp_resp.status_code == 200
    exp_text = exp_resp.text
    assert "super_secret_a1" not in exp_text
    assert "super_secret_ws" not in exp_text

    # 6. Risk control API endpoints work
    rc_get = await api_client.get("/api/v1/settings/risk-control")
    assert rc_get.status_code == 200
    assert rc_get.json()["enabled"] is True
    assert len(rc_get.json()["presets"]) == 3


@pytest.mark.asyncio
async def test_llm_provider_timeout_seconds_crud_overview_and_reporting(
    api_client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Out-of-range timeout rejected
    bad_resp = await api_client.post(
        "/api/v1/providers",
        json={
            "name": "TooFast",
            "provider_type": "openai_compat",
            "base_url": "https://api.example.com/v1",
            "api_key": "sk-test-123",
            "model": "deepseek-chat",
            "timeout_seconds": 5,
        },
    )
    assert bad_resp.status_code == 422

    # Valid custom timeout persisted and returned by overview
    create_resp = await api_client.post(
        "/api/v1/providers",
        json={
            "name": "DeepSeek Reasoner",
            "provider_type": "openai_compat",
            "base_url": "https://api.example.com/v1",
            "api_key": "sk-test-123",
            "model": "deepseek-reasoner",
            "max_tokens": 8192,
            "timeout_seconds": 240.0,
            "is_active": True,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["timeout_seconds"] == 240.0

    ov_resp = await api_client.get("/api/v1/overview")
    assert ov_resp.status_code == 200
    assert ov_resp.json()["active_llm"]["timeout_seconds"] == 240.0

    patch_resp = await api_client.patch(
        f"/api/v1/providers/{created['id']}",
        json={"timeout_seconds": 180.0},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["timeout_seconds"] == 180.0

    # Verify generate_report passes provider.timeout_seconds into llm_registry.create
    now = datetime.now(UTC)
    db_session.add(
        Note(
            platform="xiaohongshu",
            platform_note_id="timeout_test_note_1",
            title="Test Deal",
            content="Valid content",
            note_url="https://www.xiaohongshu.com/explore/timeout_test_note_1",
            first_seen_at=now,
            last_seen_at=now,
        )
    )
    await db_session.commit()

    captured_timeouts: list[float | None] = []
    from app.llm.registry import llm_registry

    orig_create = llm_registry.create

    def spy_create(*args: Any, **kwargs: Any):
        captured_timeouts.append(kwargs.get("timeout"))
        return orig_create(*args, **kwargs)

    monkeypatch.setattr(llm_registry, "create", spy_create)

    # Trigger report generation (uses extractive fallback when mocked HTTP fails, but create() is called first)
    await api_client.post(
        "/api/v1/reports/generate",
        json={"days": 7, "allow_extractive_fallback": True, "dry_run": True},
    )
    assert captured_timeouts == [180.0]


@pytest.mark.asyncio
async def test_notes_list_sorting_by_published_and_seen_timestamps(
    api_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    now = datetime.now(UTC)
    n_mid = Note(
        platform="xiaohongshu",
        platform_note_id="sort_mid",
        title="Mid",
        content="Mid",
        note_url="https://www.xiaohongshu.com/explore/sort_mid",
        published_at=now - timedelta(hours=5),
        first_seen_at=now - timedelta(hours=4),
        last_seen_at=now - timedelta(hours=2),
        latest_heat_score=50.0,
    )
    n_new = Note(
        platform="xiaohongshu",
        platform_note_id="sort_new",
        title="New",
        content="New",
        note_url="https://www.xiaohongshu.com/explore/sort_new",
        published_at=now - timedelta(hours=1),
        first_seen_at=now - timedelta(hours=3),
        last_seen_at=now - timedelta(hours=3),
        latest_heat_score=10.0,
    )
    n_old_no_pub = Note(
        platform="xiaohongshu",
        platform_note_id="sort_nopub",
        title="NoPub",
        content="NoPub",
        note_url="https://www.xiaohongshu.com/explore/sort_nopub",
        published_at=None,
        first_seen_at=now - timedelta(hours=6),
        last_seen_at=now - timedelta(hours=1),
        latest_heat_score=99.0,
    )
    db_session.add_all([n_mid, n_new, n_old_no_pub])
    await db_session.commit()

    async def _ids(sort_mode: str) -> list[str]:
        resp = await api_client.get(f"/api/v1/notes?sort={sort_mode}&limit=10")
        assert resp.status_code == 200
        return [item["platform_note_id"] for item in resp.json()["items"]]

    assert await _ids("heat") == ["sort_nopub", "sort_mid", "sort_new"]
    assert await _ids("published_desc") == ["sort_new", "sort_mid", "sort_nopub"]
    assert await _ids("published_asc") == ["sort_mid", "sort_new", "sort_nopub"]
    assert await _ids("seen_desc") == ["sort_nopub", "sort_mid", "sort_new"]
    assert await _ids("seen_asc") == ["sort_new", "sort_mid", "sort_nopub"]
