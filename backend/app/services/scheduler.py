"""APScheduler AsyncIOScheduler integration for automated crawls and periodic reports."""

from __future__ import annotations

import contextlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from croniter import croniter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db_module
from app.config import get_settings
from app.llm.base import LLMError
from app.models.entities import ScheduleJob, Topic
from app.services.alerts import send_system_alert
from app.services.crawler import crawl_topic_by_id
from app.services.cron_utils import compute_cron_next_utc
from app.services.reporting import NoCandidateNotesError, generate_report
from app.services.risk_control import get_risk_control_settings

logger = logging.getLogger(__name__)


def _is_transient_job_error(exc: Exception) -> bool:
    """Return True if a failed scheduled job error is transient and worth a delayed retry."""
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    if isinstance(exc, LLMError):
        return exc.status_code is None or exc.status_code >= 500 or exc.status_code == 429
    return False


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
            topics_with_jobs = {
                tid for j in sched_jobs for tid in j.resolved_topic_ids()
            }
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
        target_ids = job.resolved_topic_ids()
        try:
            if job.job_type == "crawl":
                if not target_ids:
                    raise ValueError("Crawl schedule job requires at least one topic")
                topic_results: list[dict[str, Any]] = []
                total_new = 0
                total_updated = 0
                statuses: list[str] = []
                errors: list[str] = []
                first_run_id: int | None = None

                for tid in target_ids:
                    try:
                        run, new_notes, updated_notes = await crawl_topic_by_id(
                            session,
                            tid,
                            trigger_type=trigger_type,
                            max_notes_override=job.max_notes_per_run,
                        )
                        if first_run_id is None:
                            first_run_id = run.id
                        total_new += new_notes
                        total_updated += updated_notes
                        statuses.append(run.status)
                        if run.error_message:
                            errors.append(f"topic={tid}: {run.error_message}")
                        topic_results.append(
                            {
                                "topic_id": tid,
                                "run_id": run.id,
                                "status": run.status,
                                "new_notes": new_notes,
                                "updated_notes": updated_notes,
                                "error_message": run.error_message,
                            }
                        )
                    except Exception as exc:
                        if len(target_ids) == 1:
                            raise
                        statuses.append("failed")
                        errors.append(f"topic={tid}: {exc}")
                        topic_results.append(
                            {
                                "topic_id": tid,
                                "status": "failed",
                                "error": str(exc)[:300],
                            }
                        )

                if len(target_ids) > 1 and all(s == "failed" for s in statuses):
                    raise RuntimeError("; ".join(errors) or "All topic crawls failed")

                if all(s == "success" for s in statuses):
                    overall_status = "success"
                elif any(s == "failed" for s in statuses):
                    overall_status = "partial_failed"
                elif any(s in ("partial", "rate_limited") for s in statuses):
                    overall_status = statuses[0] if len(target_ids) == 1 else "partial"
                else:
                    overall_status = statuses[0]

                job.last_status = overall_status
                job.last_error = "; ".join(errors)[:500] if errors else None
                detail.update(
                    {
                        "run_id": first_run_id,
                        "status": overall_status,
                        "new_notes": total_new,
                        "updated_notes": total_updated,
                        "topic_results": topic_results,
                    }
                )
            elif job.job_type == "report":
                if len(target_ids) <= 1:
                    single_tid = target_ids[0] if target_ids else None
                    try:
                        report = await generate_report(
                            session,
                            topic_id=single_tid,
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
                        if report.dispatch_status in ("failed", "partial_failed"):
                            with contextlib.suppress(Exception):
                                await send_system_alert(
                                    session,
                                    alert_key=f"dispatch_failed:{report.id}",
                                    title=f"报告推送失败：{report.title}",
                                    message="定时报告已生成，但推送到部分或全部通知渠道失败，请检查邮件/Webhook 配置。",
                                    severity="warning",
                                    cooldown_minutes=60,
                                )
                    except NoCandidateNotesError as exc:
                        job.last_status = "skipped"
                        job.last_error = str(exc)
                        detail.update({"status": "skipped", "reason": str(exc)})
                else:
                    report_ids: list[int] = []
                    total_notes = 0
                    topic_results = []
                    errors = []
                    skipped_reasons: list[str] = []
                    for tid in target_ids:
                        try:
                            rep = await generate_report(
                                session,
                                topic_id=tid,
                                days=max(int(job.report_days or 7), 1),
                                include_already_reported=bool(job.include_already_reported),
                                dispatch_all_enabled=True,
                                allow_extractive_fallback=settings.ALLOW_EXTRACTIVE_FALLBACK,
                            )
                            report_ids.append(rep.id)
                            total_notes += rep.note_count
                            topic_results.append(
                                {
                                    "topic_id": tid,
                                    "report_id": rep.id,
                                    "note_count": rep.note_count,
                                    "dispatch_status": rep.dispatch_status,
                                }
                            )
                        except NoCandidateNotesError as exc:
                            skipped_reasons.append(str(exc))
                            topic_results.append(
                                {"topic_id": tid, "status": "skipped", "reason": str(exc)}
                            )
                        except Exception as exc:
                            errors.append(f"topic={tid}: {exc}")
                            topic_results.append(
                                {"topic_id": tid, "status": "failed", "error": str(exc)[:300]}
                            )

                    if not report_ids and errors:
                        raise RuntimeError("; ".join(errors))
                    if not report_ids:
                        job.last_status = "skipped"
                        job.last_error = "; ".join(skipped_reasons)[:500]
                        detail.update({"status": "skipped", "topic_results": topic_results})
                    else:
                        job.last_status = "partial_failed" if errors else "success"
                        job.last_error = "; ".join(errors)[:500] if errors else None
                        detail.update(
                            {
                                "report_id": report_ids[0],
                                "report_ids": report_ids,
                                "note_count": total_notes,
                                "topic_results": topic_results,
                            }
                        )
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

    async def _run_schedule_job_callback(
        self,
        job_id: int,
        *,
        retry_attempt: int = 0,
    ) -> None:
        try:
            async with db_module.AsyncSessionLocal() as session:
                await self.execute_schedule_job(session, job_id, trigger_type="scheduled")
        except Exception as exc:
            logger.exception("Scheduled job %s failed (attempt=%s): %s", job_id, retry_attempt, exc)
            if _is_transient_job_error(exc) and retry_attempt < 1 and self._scheduler is not None:
                retry_at = datetime.now(UTC) + timedelta(minutes=5)
                try:
                    self._scheduler.add_job(
                        self._run_schedule_job_callback,
                        trigger=DateTrigger(run_date=retry_at, timezone=UTC),
                        id=f"schedule_job_{job_id}_retry",
                        args=[job_id],
                        kwargs={"retry_attempt": retry_attempt + 1},
                        replace_existing=True,
                        coalesce=True,
                        max_instances=1,
                    )
                    logger.info("Scheduled delayed retry for job %s at %s", job_id, retry_at.isoformat())
                    return
                except Exception:
                    logger.exception("Failed to schedule delayed retry for job %s", job_id)

            try:
                async with db_module.AsyncSessionLocal() as alert_session:
                    job_row = await alert_session.get(ScheduleJob, job_id)
                    job_name = job_row.name if job_row is not None else f"#{job_id}"
                    await send_system_alert(
                        alert_session,
                        alert_key=f"schedule_failed:{job_id}",
                        title=f"定时任务执行失败：{job_name}",
                        message=f"定时任务「{job_name}」执行失败：{str(exc)[:300]}",
                        severity="error",
                        cooldown_minutes=60,
                    )
            except Exception:
                logger.exception("Failed to send failure alert for job %s", job_id)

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
