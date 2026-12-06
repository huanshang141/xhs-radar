"""Tests for SchedulerService lifecycle, cron/interval scheduling, scheduled crawl, and empty-report suppression."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import reset_settings_cache
from app.models.entities import CrawlRun, Note, Report, Topic
from app.services.scheduler import SchedulerService, compute_next_run_time


def test_compute_next_run_time_variants() -> None:
    ref = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)

    disabled_topic = Topic(
        name="Disabled",
        platform="xiaohongshu",
        keywords_json=["k"],
        connector_mode="fixture",
        schedule_interval_minutes=60,
        enabled=False,
    )
    assert compute_next_run_time(disabled_topic, now=ref) is None

    cron_topic = Topic(
        name="Cron",
        platform="xiaohongshu",
        keywords_json=["k"],
        connector_mode="fixture",
        schedule_cron="30 12 * * *",
        schedule_interval_minutes=None,
        enabled=True,
    )
    nxt_cron = compute_next_run_time(cron_topic, now=ref)
    assert nxt_cron == datetime(2026, 12, 5, 12, 30, tzinfo=UTC)

    interval_topic = Topic(
        name="Interval",
        platform="xiaohongshu",
        keywords_json=["k"],
        connector_mode="fixture",
        schedule_cron=None,
        schedule_interval_minutes=45,
        enabled=True,
    )
    nxt_interval = compute_next_run_time(interval_topic, now=ref)
    assert nxt_interval == ref + timedelta(minutes=45)

    # Invalid cron gracefully falls back to interval
    bad_cron_topic = Topic(
        name="BadCron",
        platform="xiaohongshu",
        keywords_json=["k"],
        connector_mode="fixture",
        schedule_cron="not-a-cron",
        schedule_interval_minutes=15,
        enabled=True,
    )
    assert compute_next_run_time(bad_cron_topic, now=ref) == ref + timedelta(minutes=15)


@pytest.mark.asyncio
async def test_scheduler_service_start_sync_remove_and_scheduled_jobs(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    topic = Topic(
        name="Scheduled Fixture Topic",
        platform="xiaohongshu",
        keywords_json=["效率工具"],
        connector_mode="fixture",
        schedule_cron="0 */4 * * *",
        schedule_interval_minutes=None,
        max_notes_per_run=3,
        report_schedule_cron="0 9 * * *",
        enabled=True,
    )
    db_session.add(topic)
    await db_session.commit()
    await db_session.refresh(topic)

    monkeypatch.setenv("ENABLE_SCHEDULER", "true")
    monkeypatch.setenv("ALLOW_EXTRACTIVE_FALLBACK", "true")
    reset_settings_cache()

    svc = SchedulerService()
    assert svc.status_str() == "disabled"

    try:
        await svc.start()
        assert svc.running is True
        assert svc.status_str() == "running"
        assert svc._scheduler is not None

        crawl_job = svc._scheduler.get_job(f"crawl_topic_{topic.id}")
        report_job = svc._scheduler.get_job(f"report_topic_{topic.id}")
        assert crawl_job is not None
        assert report_job is not None

        await db_session.refresh(topic)
        assert topic.next_run_at is not None

        # sync_topic with enabled=False removes jobs and returns None
        topic.enabled = False
        assert svc.sync_topic(topic) is None
        assert svc._scheduler.get_job(f"crawl_topic_{topic.id}") is None
        assert svc._scheduler.get_job(f"report_topic_{topic.id}") is None

        # Re-enable and sync with interval trigger, then remove_topic
        topic.enabled = True
        topic.schedule_cron = None
        topic.schedule_interval_minutes = 30
        nxt = svc.sync_topic(topic)
        assert nxt is not None
        assert svc._scheduler.get_job(f"crawl_topic_{topic.id}") is not None
        assert svc._scheduler.get_job(f"report_topic_{topic.id}") is not None

        svc.remove_topic(topic.id)
        assert svc._scheduler.get_job(f"crawl_topic_{topic.id}") is None
        assert svc._scheduler.get_job(f"report_topic_{topic.id}") is None

        # Execute _run_scheduled_crawl and verify notes + scheduled CrawlRun are persisted
        await svc._run_scheduled_crawl(topic.id)
        run = (
            await db_session.execute(
                select(CrawlRun).where(CrawlRun.topic_id == topic.id)
            )
        ).scalar_one()
        assert run.trigger_type == "scheduled"
        assert run.status == "success"
        assert run.notes_new == 3

        note_count = (await db_session.execute(select(func.count(Note.id)))).scalar_one()
        assert note_count == 3

        # Execute _run_scheduled_report -> creates 1 report for the 3 unreported notes
        await svc._run_scheduled_report(topic.id)
        reports_after_1 = (
            await db_session.execute(select(Report).where(Report.topic_id == topic.id))
        ).scalars().all()
        assert len(reports_after_1) == 1
        assert reports_after_1[0].note_count == 3

        # Execute _run_scheduled_report again -> 0 unreported notes -> suppresses empty report
        await svc._run_scheduled_report(topic.id)
        reports_after_2 = (
            await db_session.execute(select(Report).where(Report.topic_id == topic.id))
        ).scalars().all()
        assert len(reports_after_2) == 1
    finally:
        await svc.shutdown()
        assert svc.running is False
        assert svc.status_str() == "disabled"
