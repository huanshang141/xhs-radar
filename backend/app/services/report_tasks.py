"""Asynchronous background report generation task runner and status store."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db_module
from app.models.entities import ReportGenerationTask, Topic
from app.models.schemas import ReportGenerateRequest, ReportTaskOut, redact_sensitive_text
from app.services.prompts import get_app_locale
from app.services.reporting import generate_report
from app.services.trends import ensure_utc

logger = logging.getLogger(__name__)

_active_tasks: set[asyncio.Task[Any]] = set()


def report_task_to_schema(task: ReportGenerationTask) -> ReportTaskOut:
    return ReportTaskOut(
        id=task.id,
        topic_id=task.topic_id,
        topic_name=task.topic_name,
        status=task.status,
        stage=task.stage,
        progress=task.progress,
        message=task.message,
        days=task.days,
        include_already_reported=task.include_already_reported,
        include_images=task.include_images,
        include_comments=bool(getattr(task, "include_comments", False)),
        dry_run=task.dry_run,
        allow_extractive_fallback=task.allow_extractive_fallback,
        report_id=task.report_id,
        note_count=task.note_count,
        llm_provider_name=task.llm_provider_name,
        llm_model=task.llm_model,
        error_message=task.error_message,
        created_at=ensure_utc(task.created_at) or datetime.now(UTC),
        started_at=ensure_utc(task.started_at),
        finished_at=ensure_utc(task.finished_at),
        updated_at=ensure_utc(task.updated_at) or datetime.now(UTC),
    )


async def enqueue_report_task(
    session: AsyncSession,
    payload: ReportGenerateRequest,
) -> ReportGenerationTask:
    locale = await get_app_locale(session)
    topic_name = "全主题综合简报" if locale != "en-US" else "Cross-Topic Digest"
    if payload.topic_id is not None:
        topic = await session.get(Topic, payload.topic_id)
        if topic is None:
            raise LookupError(f"Topic {payload.topic_id} not found")
        topic_name = topic.name

    now = datetime.now(UTC)
    task = ReportGenerationTask(
        topic_id=payload.topic_id,
        topic_name=topic_name,
        status="queued",
        stage="queued",
        progress=5,
        message="任务已加入队列，等待开始...",
        days=payload.days,
        include_already_reported=payload.include_already_reported,
        include_images=payload.include_images,
        include_comments=payload.include_comments,
        dry_run=payload.dry_run,
        allow_extractive_fallback=payload.allow_extractive_fallback,
        custom_prompt_override=(
            payload.custom_prompt_override.strip()
            if payload.custom_prompt_override and payload.custom_prompt_override.strip()
            else None
        ),
        channel_ids_json=payload.channel_ids,
        created_at=now,
        updated_at=now,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)

    bg_task = asyncio.create_task(_run_report_task(task.id))
    _active_tasks.add(bg_task)
    bg_task.add_done_callback(_active_tasks.discard)
    return task


async def _run_report_task(task_id: int) -> None:
    now = datetime.now(UTC)
    try:
        async with db_module.AsyncSessionLocal() as session:
            task = await session.get(ReportGenerationTask, task_id)
            if task is None:
                return
            task.status = "running"
            task.stage = "loading_notes"
            task.progress = 10
            task.started_at = now
            task.updated_at = now
            task.message = "正在初始化报告生成上下文..."
            await session.commit()

            topic_id = task.topic_id
            days = task.days
            include_already_reported = task.include_already_reported
            include_images = bool(getattr(task, "include_images", True))
            include_comments = bool(getattr(task, "include_comments", False))
            channel_ids = list(task.channel_ids_json) if task.channel_ids_json else None
            dry_run = task.dry_run
            allow_extractive_fallback = task.allow_extractive_fallback
            custom_prompt_override = task.custom_prompt_override

        async def _progress_cb(stage: str, pct: int, msg: str) -> None:
            try:
                async with db_module.AsyncSessionLocal() as ps:
                    row = await ps.get(ReportGenerationTask, task_id)
                    if row is None:
                        return
                    row.stage = stage
                    row.progress = max(0, min(100, int(pct)))
                    row.message = msg
                    row.updated_at = datetime.now(UTC)
                    await ps.commit()
            except Exception as exc:
                logger.debug("Failed to update progress for report task %s: %s", task_id, exc)

        async with db_module.AsyncSessionLocal() as work_session:
            report = await generate_report(
                work_session,
                topic_id=topic_id,
                days=days,
                include_already_reported=include_already_reported,
                channel_ids=channel_ids,
                dry_run=dry_run,
                allow_extractive_fallback=allow_extractive_fallback,
                custom_prompt_override=custom_prompt_override,
                include_images=include_images,
                include_comments=include_comments,
                progress_cb=_progress_cb,
            )

        done_at = datetime.now(UTC)
        async with db_module.AsyncSessionLocal() as final_session:
            task = await final_session.get(ReportGenerationTask, task_id)
            if task is not None:
                task.status = "completed"
                task.stage = "completed"
                task.progress = 100
                task.report_id = report.id
                task.note_count = report.note_count
                task.llm_provider_name = report.llm_provider_name
                task.llm_model = report.llm_model
                task.message = f"生成完成：{report.title}"
                task.error_message = None
                task.finished_at = done_at
                task.updated_at = done_at
                await final_session.commit()
    except Exception as exc:
        logger.warning("Async report generation task %s failed: %s", task_id, exc)
        fail_at = datetime.now(UTC)
        safe_err = redact_sensitive_text(str(exc))[:1000]
        try:
            async with db_module.AsyncSessionLocal() as err_session:
                task = await err_session.get(ReportGenerationTask, task_id)
                if task is not None:
                    task.status = "failed"
                    task.stage = "failed"
                    task.progress = 100
                    task.error_message = safe_err
                    task.message = "报告生成失败"
                    task.finished_at = fail_at
                    task.updated_at = fail_at
                    await err_session.commit()
        except Exception:
            logger.exception("Failed to persist failure status for report task %s", task_id)


async def shutdown_report_tasks() -> None:
    if not _active_tasks:
        return
    pending = list(_active_tasks)
    for t in pending:
        t.cancel()
    for t in pending:
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await t
