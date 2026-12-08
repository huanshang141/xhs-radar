"""Tests for proactive system alerts, multimodal auto-degrade, and scheduled job delayed retry."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import reset_settings_cache
from app.llm.base import LLMError, LLMProviderAdapter
from app.llm.summarizer import TopicSummarizer
from app.models.entities import (
    Note,
    NotificationChannel,
    PlatformCredential,
    Report,
    ScheduleJob,
)
from app.services.alerts import send_system_alert
from app.services.media_storage import get_media_root
from app.services.scheduler import SchedulerService, _is_transient_job_error

PNG_1X1_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.mark.asyncio
async def test_system_alert_dedup_and_active_alerts_api(
    api_client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent_titles: list[str] = []

    class FakeChannelAdapter:
        async def send(self, payload: Any, config: dict[str, Any], *, dry_run: bool = False) -> dict[str, Any]:
            sent_titles.append(payload.title)
            return {"ok": True}

    from app.notifications.registry import notification_registry

    monkeypatch.setattr(notification_registry, "get", lambda _ctype: FakeChannelAdapter())

    ch = NotificationChannel(
        name="Test Webhook",
        channel_type="webhook",
        config_json={"url": "https://example.local/hook"},
        enabled=True,
    )
    db_session.add(ch)
    await db_session.commit()

    now = datetime.now(UTC)
    ok1 = await send_system_alert(
        db_session,
        alert_key="cred_expired:xiaohongshu",
        title="凭证失效",
        message="需要重新登录",
        severity="error",
        cooldown_minutes=60,
        now=now,
    )
    assert ok1 is True
    assert len(sent_titles) == 1

    # Within cooldown -> deduplicated
    ok2 = await send_system_alert(
        db_session,
        alert_key="cred_expired:xiaohongshu",
        title="凭证失效",
        message="重复告警",
        severity="error",
        cooldown_minutes=60,
        now=now + timedelta(minutes=10),
    )
    assert ok2 is False
    assert len(sent_titles) == 1

    # Populate expired credential, failed job, and failed recent report -> /api/v1/alerts returns all 3
    db_session.add(
        PlatformCredential(
            name="XHS Main",
            platform="xiaohongshu",
            auth_type="cookie",
            cookie_str="a1=abc",
            is_active=True,
            status="expired",
            last_error="Login required",
        )
    )
    db_session.add(
        ScheduleJob(
            name="每日早报",
            job_type="report",
            trigger_type="cron",
            cron_expr="20 10 * * *",
            enabled=True,
            last_status="failed",
            last_error="Timeout",
        )
    )
    db_session.add(
        Report(
            title="Test Report",
            period_start=now - timedelta(days=1),
            period_end=now,
            summary_markdown="md",
            structured_json={},
            note_count=1,
            dispatch_status="failed",
            dispatch_log_json=[],
            created_at=now,
        )
    )
    await db_session.commit()

    resp = await api_client.get("/api/v1/alerts")
    assert resp.status_code == 200
    categories = {item["category"] for item in resp.json()}
    assert {"credential_expired", "schedule_failed", "dispatch_failed"} <= categories


@pytest.mark.asyncio
async def test_summarizer_auto_degrades_on_image_400(db_session: AsyncSession) -> None:
    reset_settings_cache()
    root = get_media_root()
    img_dir = root / "notes" / "xiaohongshu" / "degrade_note_1"
    img_dir.mkdir(parents=True, exist_ok=True)
    img_path = img_dir / "img_00.png"
    img_path.write_bytes(PNG_1X1_BYTES)

    now = datetime.now(UTC)
    note = Note(
        platform="xiaohongshu",
        platform_note_id="degrade_note_1",
        title="多模态降级测试",
        content="正文内容",
        note_url="https://www.xiaohongshu.com/explore/degrade_note_1",
        local_images_json=[
            {"index": 0, "rel_path": img_path.relative_to(root).as_posix(), "mime_type": "image/png"}
        ],
        first_seen_at=now,
        last_seen_at=now,
    )

    class DegradeTestAdapter(LLMProviderAdapter):
        def __init__(self) -> None:
            self.calls: list[list[dict[str, Any]]] = []
            self.last_usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}

        async def complete(self, messages: list[dict[str, Any]], *, json_mode: bool = False) -> str:
            self.calls.append(messages)
            user_content = messages[1]["content"]
            if isinstance(user_content, list):
                raise LLMError("LLM bad request (400): image pixel limit exceeded", status_code=400)
            return (
                '{"executive_summary":"纯文本降级成功","key_insights":["ok"],'
                '"user_interest_highlights":[],"overall_sentiment":"neutral","recommended_actions":[]}'
            )

        async def health_check(self) -> dict[str, Any]:
            return {"ok": True}

    adapter = DegradeTestAdapter()
    summarizer = TopicSummarizer()
    summary, md = await summarizer.summarize("测试主题", [note], adapter, include_images=True)
    assert len(adapter.calls) == 2
    assert summary.executive_summary == "纯文本降级成功"
    assert summarizer.last_analysis_meta["degraded_text_only"] is True
    assert "自动降级为纯文本摘要模式" in md


@pytest.mark.asyncio
async def test_scheduler_delayed_retry_only_for_transient_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _is_transient_job_error(LLMError("Server error", status_code=503)) is True
    assert _is_transient_job_error(LLMError("Rate limit", status_code=429)) is True
    assert _is_transient_job_error(TimeoutError("timed out")) is True
    assert _is_transient_job_error(LLMError("Bad request", status_code=400)) is False

    svc = SchedulerService()

    class FakeScheduler:
        def __init__(self) -> None:
            self.added: list[dict[str, Any]] = []

        def add_job(self, func: Any, **kwargs: Any) -> None:
            self.added.append({"func": func, **kwargs})

    fake_sched = FakeScheduler()
    svc._scheduler = fake_sched  # type: ignore[assignment]

    async def fail_transient(*args: Any, **kwargs: Any) -> Any:
        raise LLMError("Upstream 503", status_code=503)

    monkeypatch.setattr(svc, "execute_schedule_job", fail_transient)
    await svc._run_schedule_job_callback(42, retry_attempt=0)
    assert len(fake_sched.added) == 1
    assert fake_sched.added[0]["id"] == "schedule_job_42_retry"
    assert fake_sched.added[0]["kwargs"] == {"retry_attempt": 1}

    # Non-transient 400 error should NOT schedule retry
    fake_sched.added.clear()

    async def fail_bad_request(*args: Any, **kwargs: Any) -> Any:
        raise LLMError("Bad request", status_code=400)

    monkeypatch.setattr(svc, "execute_schedule_job", fail_bad_request)
    await svc._run_schedule_job_callback(42, retry_attempt=0)
    assert fake_sched.added == []
