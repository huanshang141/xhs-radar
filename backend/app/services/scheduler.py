"""APScheduler AsyncIOScheduler integration for automated crawls and periodic reports."""

from __future__ import annotations

import contextlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from croniter import croniter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db_module
from app.config import get_settings
from app.models.entities import ScheduleJob, Topic
from app.services.crawler import crawl_topic_by_id
from app.services.cron_utils import compute_cron_next_utc
from app.services.reporting import NoCandidateNotesError, generate_report
from app.services.risk_control import get_risk_control_settings

logger = logging.getLogger(__name__)


def compute_next_run_time(topic: Topic, now: datetime | None = None) -> datetime | None:
    if not topic.enabled:
        return None
    if not topic.schedule_cron and not topic.schedule_interval_minutes:
        return None
    ref = now or datetime.now(UTC)
    if topic.schedule_cron and topic.schedule_cron.strip():
        try:
            it = croniter(topic.schedule_cron.strip(), ref)
            nxt = it.get_next(datetime)
            return nxt.replace(tzinfo=UTC) if nxt.tzinfo is None else nxt.astimezone(UTC)
        except Exception:
            pass
    minutes = max(int(topic.schedule_interval_minutes or 360), 5)
    return ref + timedelta(minutes=minutes)


def compute_schedule_next_run(
    job: ScheduleJob,
    now: datetime | None = None,
) -> datetime | None:
    if not job.enabled:
        return None
    ref = now or datetime.now(UTC)
    if job.trigger_type == "cron" and job.cron_expr and job.cron_expr.strip():
        nxt = compute_cron_next_utc(job.cron_expr.strip(), job.timezone or "Asia/Shanghai", now=ref)
        if nxt is not None:
            return nxt
    minutes = max(int(job.interval_minutes or 360), 5)
    return ref + timedelta(minutes=minutes)


class SchedulerService:
    """Manages APScheduler crawl and report jobs synchronized with Topic rows."""

    def __init__(self) -> None:
        self._scheduler: AsyncIOScheduler | None = None
        self.running: bool = False

    def status_str(self) -> str:
        return "running" if self.running else "disabled"

    async def start(self) -> None:
        settings = get_settings()
        if not settings.ENABLE_SCHEDULER:
            self.running = False
            return

        if self._scheduler is not None and self.running:
            return

        self._scheduler = AsyncIOScheduler(timezone=UTC)
        self._scheduler.start()
        self.running = True

        async with db_module.AsyncSessionLocal() as session:
            risk_cfg = await get_risk_control_settings(session)
            crawl_jitter = int(risk_cfg["schedule_jitter_seconds"]) if risk_cfg["enabled"] else 0

            # 1. Sync decoupled ScheduleJob entries first
            sched_jobs = list(
                (await session.execute(select(ScheduleJob).where(ScheduleJob.enabled.is_(True))))
                .scalars()
                .all()
            )
            topics_with_jobs = {j.topic_id for j in sched_jobs if j.topic_id is not None}
            for sjob in sched_jobs:
                sjob.next_run_at = self.sync_schedule_job(sjob, jitter_seconds=crawl_jitter)

            # 2. Legacy compatibility: sync Topic-level schedules only if no ScheduleJob exists for that topic
            stmt = select(Topic).where(Topic.enabled.is_(True))
            topics = list((await session.execute(stmt)).scalars().all())
            for topic in topics:
                if topic.id in topics_with_jobs:
                    continue
                if not topic.schedule_cron and not topic.schedule_interval_minutes:
                    continue
                nxt = self.sync_topic(topic)
                topic.next_run_at = nxt
            await session.commit()

    async def shutdown(self) -> None:
        if self._scheduler is not None:
            with contextlib.suppress(Exception):
                self._scheduler.shutdown(wait=False)
            self._scheduler = None
        self.running = False

    def remove_topic(self, topic_id: int) -> None:
        if self._scheduler is None:
            return
        for job_id in (f"crawl_topic_{topic_id}", f"report_topic_{topic_id}"):
            if self._scheduler.get_job(job_id) is not None:
                self._scheduler.remove_job(job_id)

    def sync_topic(self, topic: Topic) -> datetime | None:
        self.remove_topic(topic.id)
        if not topic.enabled:
            return None
        if not topic.schedule_cron and not topic.schedule_interval_minutes:
            return None

        computed_next = compute_next_run_time(topic)
        if self._scheduler is None or not self.running:
            return computed_next

        crawl_job_id = f"crawl_topic_{topic.id}"
        trigger = None
        if topic.schedule_cron and topic.schedule_cron.strip():
            try:
                trigger = CronTrigger.from_crontab(topic.schedule_cron.strip(), timezone=UTC)
            except ValueError as exc:
                logger.warning(
                    "Invalid schedule_cron %r for topic %s; falling back to interval: %s",
                    topic.schedule_cron,
                    topic.id,
                    exc,
                )
        if trigger is None:
            minutes = max(int(topic.schedule_interval_minutes or 360), 5)
            trigger = IntervalTrigger(minutes=minutes, timezone=UTC)

        crawl_job = self._scheduler.add_job(
            self._run_scheduled_crawl,
            trigger=trigger,
            id=crawl_job_id,
            args=[topic.id],
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

        if topic.report_schedule_cron and topic.report_schedule_cron.strip():
            report_job_id = f"report_topic_{topic.id}"
            try:
                rep_trigger = CronTrigger.from_crontab(
                    topic.report_schedule_cron.strip(), timezone=UTC
                )
                self._scheduler.add_job(
                    self._run_scheduled_report,
                    trigger=rep_trigger,
                    id=report_job_id,
                    args=[topic.id],
                    replace_existing=True,
                    coalesce=True,
                    max_instances=1,
                )
            except ValueError as exc:
                logger.warning("Invalid report_schedule_cron for topic %s: %s", topic.id, exc)

        next_fire = getattr(crawl_job, "next_run_time", None)
        return next_fire or computed_next

    def remove_schedule_job(self, job_id: int) -> None:
        if self._scheduler is None:
            return
        sched_id = f"schedule_job_{job_id}"
        if self._scheduler.get_job(sched_id) is not None:
            self._scheduler.remove_job(sched_id)

    def sync_schedule_job(
        self,
        job: ScheduleJob,
        *,
        jitter_seconds: int | None = None,
    ) -> datetime | None:
        self.remove_schedule_job(job.id)
        if not job.enabled:
            return None

        computed_next = compute_schedule_next_run(job)
        if self._scheduler is None or not self.running:
            return computed_next

        try:
            tz = ZoneInfo(job.timezone or "Asia/Shanghai")
        except Exception:
            tz = ZoneInfo("Asia/Shanghai")

        trigger = None
        if job.trigger_type == "cron" and job.cron_expr and job.cron_expr.strip():
            try:
                trigger = CronTrigger.from_crontab(job.cron_expr.strip(), timezone=tz)
            except ValueError as exc:
                logger.warning("Invalid cron_expr %r for ScheduleJob %s: %s", job.cron_expr, job.id, exc)

        if trigger is None:
            minutes = max(int(job.interval_minutes or 360), 5)
            trigger = IntervalTrigger(minutes=minutes, timezone=tz)

        add_kwargs: dict[str, Any] = {
            "trigger": trigger,
            "id": f"schedule_job_{job.id}",
            "args": [job.id],
            "replace_existing": True,
            "coalesce": True,
            "max_instances": 1,
        }
        if job.job_type == "crawl" and jitter_seconds and int(jitter_seconds) > 0:
            add_kwargs["jitter"] = int(jitter_seconds)

        ap_job = self._scheduler.add_job(
            self._run_schedule_job_callback,
            **add_kwargs,
        )
        next_fire = getattr(ap_job, "next_run_time", None)
        return next_fire or computed_next

    async def resync_crawl_schedule_jobs(self, session: AsyncSession) -> None:
        risk_cfg = await get_risk_control_settings(session)
        crawl_jitter = int(risk_cfg["schedule_jitter_seconds"]) if risk_cfg["enabled"] else 0
        jobs = list(
            (
                await session.execute(
                    select(ScheduleJob).where(
                        ScheduleJob.enabled.is_(True),
                        ScheduleJob.job_type == "crawl",
                    )
                )
            )
            .scalars()
            .all()
        )
        for job in jobs:
            job.next_run_at = self.sync_schedule_job(job, jitter_seconds=crawl_jitter)
        await session.commit()

    async def execute_schedule_job(
        self,
        session: AsyncSession,
        job_id: int,
        *,
        trigger_type: str = "scheduled",
    ) -> dict[str, Any]:
        job = await session.get(ScheduleJob, job_id)
        if job is None:
            raise LookupError(f"ScheduleJob {job_id} not found")

        settings = get_settings()
        now = datetime.now(UTC)
        detail: dict[str, Any] = {"job_id": job.id, "job_type": job.job_type}
        try:
            if job.job_type == "crawl":
                if job.topic_id is None:
                    raise ValueError("Crawl schedule job requires topic_id")
                run, new_notes, updated_notes = await crawl_topic_by_id(
                    session,
                    job.topic_id,
                    trigger_type=trigger_type,
                    max_notes_override=job.max_notes_per_run,
                )
                job.last_status = run.status
                job.last_error = run.error_message
                detail.update(
                    {
                        "run_id": run.id,
                        "status": run.status,
                        "new_notes": new_notes,
                        "updated_notes": updated_notes,
                    }
                )
            elif job.job_type == "report":
                try:
                    report = await generate_report(
                        session,
                        topic_id=job.topic_id,
                        days=max(int(job.report_days or 7), 1),
                        include_already_reported=bool(job.include_already_reported),
                        dispatch_all_enabled=True,
                        allow_extractive_fallback=settings.ALLOW_EXTRACTIVE_FALLBACK,
                    )
                    job.last_status = "success"
                    job.last_error = None
                    detail.update(
                        {
                            "report_id": report.id,
                            "note_count": report.note_count,
                            "dispatch_status": report.dispatch_status,
                        }
                    )
                except NoCandidateNotesError as exc:
                    job.last_status = "skipped"
                    job.last_error = str(exc)
                    detail.update({"status": "skipped", "reason": str(exc)})
            else:
                raise ValueError(f"Unsupported job_type: {job.job_type}")
        except Exception as exc:
            job.last_status = "failed"
            job.last_error = str(exc)[:500]
            job.last_run_at = now
            job.next_run_at = compute_schedule_next_run(job, now=now)
            await session.commit()
            raise

        job.last_run_at = now
        job.next_run_at = compute_schedule_next_run(job, now=now)
        await session.commit()
        await session.refresh(job)
        return detail

    async def _run_schedule_job_callback(self, job_id: int) -> None:
        try:
            async with db_module.AsyncSessionLocal() as session:
                await self.execute_schedule_job(session, job_id, trigger_type="scheduled")
        except Exception as exc:
            logger.exception("Scheduled job %s failed: %s", job_id, exc)

    async def _run_scheduled_crawl(self, topic_id: int) -> None:
        try:
            async with db_module.AsyncSessionLocal() as session:
                await crawl_topic_by_id(session, topic_id, trigger_type="scheduled")
                topic = await session.get(Topic, topic_id)
                if topic is not None:
                    topic.next_run_at = compute_next_run_time(topic)
                    await session.commit()
        except Exception as exc:
            logger.exception("Scheduled crawl failed for topic %s: %s", topic_id, exc)

    async def _run_scheduled_report(self, topic_id: int) -> None:
        settings = get_settings()
        try:
            async with db_module.AsyncSessionLocal() as session:
                await generate_report(
                    session,
                    topic_id=topic_id,
                    days=7,
                    include_already_reported=False,
                    dispatch_all_enabled=True,
                    allow_extractive_fallback=settings.ALLOW_EXTRACTIVE_FALLBACK,
                )
        except NoCandidateNotesError:
            logger.info("Scheduled report skipped for topic %s: 0 unreported notes", topic_id)
        except Exception as exc:
            logger.exception("Scheduled report failed for topic %s: %s", topic_id, exc)


scheduler_service = SchedulerService()
