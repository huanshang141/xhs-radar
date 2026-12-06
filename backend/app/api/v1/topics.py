"""Topic CRUD and manual crawl trigger endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.entities import CrawlRun, ScheduleJob, Topic, TopicNote
from app.models.schemas import (
    CrawlRunOut,
    DeleteResponse,
    TopicCreate,
    TopicOut,
    TopicUpdate,
    TriggerRunResponse,
)
from app.services.crawler import crawl_topic_by_id, release_topic_lock
from app.services.scheduler import compute_next_run_time, scheduler_service
from app.services.trends import ensure_utc

router = APIRouter(prefix="/topics", tags=["topics"])


def _topic_to_out(topic: Topic, note_count: int = 0, schedule_count: int = 0) -> TopicOut:
    return TopicOut(
        id=topic.id,
        name=topic.name,
        platform=topic.platform,
        keywords=list(topic.keywords_json or []),
        connector_mode=topic.connector_mode,
        schedule_cron=topic.schedule_cron,
        schedule_interval_minutes=topic.schedule_interval_minutes,
        max_notes_per_run=topic.max_notes_per_run,
        search_sort=topic.search_sort or "general",
        max_note_age_days=topic.max_note_age_days,
        report_sort_by=topic.report_sort_by or "heat",
        report_schedule_cron=topic.report_schedule_cron,
        custom_prompt=topic.custom_prompt,
        enabled=topic.enabled,
        last_run_at=ensure_utc(topic.last_run_at),
        next_run_at=ensure_utc(topic.next_run_at),
        note_count=note_count,
        schedule_count=schedule_count,
        created_at=ensure_utc(topic.created_at) or datetime.now(UTC),
        updated_at=ensure_utc(topic.updated_at) or datetime.now(UTC),
    )


def _run_to_out(run: CrawlRun, topic_name: str | None = None) -> CrawlRunOut:
    return CrawlRunOut(
        id=run.id,
        topic_id=run.topic_id,
        topic_name=topic_name,
        platform=run.platform,
        trigger_type=run.trigger_type,
        status=run.status,
        notes_fetched=run.notes_fetched,
        notes_new=run.notes_new,
        notes_updated=run.notes_updated,
        error_message=run.error_message,
        started_at=ensure_utc(run.started_at) or datetime.now(UTC),
        finished_at=ensure_utc(run.finished_at),
    )


@router.get("", response_model=list[TopicOut])
async def list_topics(session: AsyncSession = Depends(get_db)) -> list[TopicOut]:
    topics = list(
        (await session.execute(select(Topic).order_by(Topic.id.desc()))).scalars().all()
    )
    counts_rows = (
        await session.execute(
            select(TopicNote.topic_id, func.count(TopicNote.id)).group_by(TopicNote.topic_id)
        )
    ).all()
    counts = {tid: int(cnt) for tid, cnt in counts_rows}
    all_scheds = list((await session.execute(select(ScheduleJob))).scalars().all())
    sched_counts: dict[int, int] = {}
    for job in all_scheds:
        for tid in job.resolved_topic_ids():
            sched_counts[tid] = sched_counts.get(tid, 0) + 1
    return [_topic_to_out(t, counts.get(t.id, 0), sched_counts.get(t.id, 0)) for t in topics]


@router.post("", response_model=TopicOut, status_code=status.HTTP_201_CREATED)
async def create_topic(
    payload: TopicCreate,
    session: AsyncSession = Depends(get_db),
) -> TopicOut:
    existing = (
        await session.execute(select(Topic).where(Topic.name == payload.name))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Topic with name '{payload.name}' already exists",
        )

    now = datetime.now(UTC)
    topic = Topic(
        name=payload.name.strip(),
        platform=payload.platform.strip().lower(),
        keywords_json=payload.keywords,
        connector_mode=payload.connector_mode,
        schedule_cron=payload.schedule_cron.strip() if payload.schedule_cron else None,
        schedule_interval_minutes=payload.schedule_interval_minutes,
        max_notes_per_run=payload.max_notes_per_run,
        search_sort=payload.search_sort,
        max_note_age_days=payload.max_note_age_days,
        report_sort_by=payload.report_sort_by,
        report_schedule_cron=(
            payload.report_schedule_cron.strip() if payload.report_schedule_cron else None
        ),
        custom_prompt=payload.custom_prompt.strip() if payload.custom_prompt else None,
        enabled=payload.enabled,
        created_at=now,
        updated_at=now,
    )
    session.add(topic)
    await session.flush()

    topic.next_run_at = scheduler_service.sync_topic(topic) or compute_next_run_time(topic)
    await session.commit()
    await session.refresh(topic)
    return _topic_to_out(topic, 0)


@router.patch("/{topic_id}", response_model=TopicOut)
async def update_topic(
    topic_id: int,
    payload: TopicUpdate,
    session: AsyncSession = Depends(get_db),
) -> TopicOut:
    topic = await session.get(Topic, topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail=f"Topic {topic_id} not found")

    if payload.name is not None and payload.name.strip() != topic.name:
        dup = (
            await session.execute(select(Topic).where(Topic.name == payload.name.strip()))
        ).scalar_one_or_none()
        if dup is not None:
            raise HTTPException(status_code=409, detail=f"Topic '{payload.name}' already exists")
        topic.name = payload.name.strip()

    if payload.platform is not None:
        topic.platform = payload.platform.strip().lower()
    if payload.keywords is not None:
        topic.keywords_json = payload.keywords
    if payload.connector_mode is not None:
        topic.connector_mode = payload.connector_mode
    if "schedule_cron" in payload.model_fields_set:
        topic.schedule_cron = payload.schedule_cron.strip() if payload.schedule_cron else None
    if "schedule_interval_minutes" in payload.model_fields_set:
        topic.schedule_interval_minutes = payload.schedule_interval_minutes
    if payload.max_notes_per_run is not None:
        topic.max_notes_per_run = payload.max_notes_per_run
    if payload.search_sort is not None:
        topic.search_sort = payload.search_sort
    if "max_note_age_days" in payload.model_fields_set:
        topic.max_note_age_days = payload.max_note_age_days
    if payload.report_sort_by is not None:
        topic.report_sort_by = payload.report_sort_by
    if "report_schedule_cron" in payload.model_fields_set:
        topic.report_schedule_cron = (
            payload.report_schedule_cron.strip() if payload.report_schedule_cron else None
        )
    if "custom_prompt" in payload.model_fields_set:
        topic.custom_prompt = payload.custom_prompt.strip() if payload.custom_prompt else None
    if payload.enabled is not None:
        topic.enabled = payload.enabled

    topic.updated_at = datetime.now(UTC)
    topic.next_run_at = scheduler_service.sync_topic(topic)

    await session.commit()
    await session.refresh(topic)
    count = int(
        (
            await session.execute(
                select(func.count(TopicNote.id)).where(TopicNote.topic_id == topic.id)
            )
        ).scalar()
        or 0
    )
    all_scheds = list((await session.execute(select(ScheduleJob))).scalars().all())
    sched_count = sum(1 for job in all_scheds if topic.id in job.resolved_topic_ids())
    return _topic_to_out(topic, count, sched_count)


@router.delete("/{topic_id}", response_model=DeleteResponse)
async def delete_topic(
    topic_id: int,
    session: AsyncSession = Depends(get_db),
) -> DeleteResponse:
    topic = await session.get(Topic, topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail=f"Topic {topic_id} not found")

    scheduler_service.remove_topic(topic_id)
    release_topic_lock(topic_id)

    all_scheds = list((await session.execute(select(ScheduleJob))).scalars().all())
    for job in all_scheds:
        tids = job.resolved_topic_ids()
        if topic_id not in tids:
            continue
        remaining = [tid for tid in tids if tid != topic_id]
        if not remaining:
            scheduler_service.remove_schedule_job(job.id)
            await session.delete(job)
        else:
            job.topic_ids_json = remaining
            job.topic_id = remaining[0] if len(remaining) == 1 else None

    await session.delete(topic)
    await session.commit()
    return DeleteResponse(deleted=True, id=topic_id)


@router.post("/{topic_id}/run", response_model=TriggerRunResponse)
async def trigger_topic_run(
    topic_id: int,
    session: AsyncSession = Depends(get_db),
) -> TriggerRunResponse:
    topic = await session.get(Topic, topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail=f"Topic {topic_id} not found")

    run, new_notes, updated_notes = await crawl_topic_by_id(
        session, topic_id, trigger_type="manual"
    )
    return TriggerRunResponse(
        run=_run_to_out(run, topic.name),
        new_notes=new_notes,
        updated_notes=updated_notes,
    )
