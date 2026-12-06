"""Decoupled schedule job CRUD, manual execution, and visual Cron preview endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.entities import ScheduleJob, Topic
from app.models.schemas import (
    CronPreviewRequest,
    CronPreviewResponse,
    DeleteResponse,
    OptionalQueryBool,
    OptionalQueryInt,
    OptionalQueryStr,
    ScheduleJobCreate,
    ScheduleJobOut,
    ScheduleJobUpdate,
    ScheduleRunResponse,
)
from app.services.cron_utils import (
    describe_cron,
    describe_interval,
    preview_cron_runs,
    validate_cron_and_timezone,
)
from app.services.risk_control import get_risk_control_settings
from app.services.scheduler import compute_schedule_next_run, scheduler_service
from app.services.trends import ensure_utc

router = APIRouter(prefix="/schedules", tags=["schedules"])


async def _load_topic_name_map(session: AsyncSession) -> dict[int, str]:
    rows = (await session.execute(select(Topic.id, Topic.name))).all()
    return {int(tid): str(name) for tid, name in rows}


async def _resolve_and_validate_topic_ids(
    session: AsyncSession,
    raw_ids: list[int | None],
) -> tuple[list[int], dict[int, str]]:
    cleaned: list[int] = []
    for item in raw_ids:
        if item is None:
            continue
        tid = int(item)
        if tid > 0 and tid not in cleaned:
            cleaned.append(tid)
    if not cleaned:
        return [], {}
    rows = (
        await session.execute(select(Topic.id, Topic.name).where(Topic.id.in_(cleaned)))
    ).all()
    name_map = {int(tid): str(name) for tid, name in rows}
    missing = [tid for tid in cleaned if tid not in name_map]
    if missing:
        raise HTTPException(status_code=404, detail=f"Topic {missing[0]} not found")
    return cleaned, name_map


def _job_to_out(job: ScheduleJob, topic_name_map: dict[int, str]) -> ScheduleJobOut:
    tz = job.timezone or "Asia/Shanghai"
    if job.trigger_type == "cron" and job.cron_expr:
        try:
            desc = describe_cron(job.cron_expr, tz)
        except ValueError:
            desc = {
                "zh-CN": f"Cron: {job.cron_expr} ({tz})",
                "en-US": f"Cron: {job.cron_expr} ({tz})",
            }
    else:
        desc = describe_interval(job.interval_minutes or 360)

    tids = job.resolved_topic_ids()
    tnames = [topic_name_map[tid] for tid in tids if tid in topic_name_map]
    primary_id = tids[0] if len(tids) == 1 else job.topic_id
    combined_name = "、".join(tnames) if tnames else None

    return ScheduleJobOut(
        id=job.id,
        name=job.name,
        job_type=job.job_type,
        topic_id=primary_id,
        topic_name=combined_name,
        topic_ids=tids,
        topic_names=tnames,
        trigger_type=job.trigger_type,
        interval_minutes=job.interval_minutes,
        cron_expr=job.cron_expr,
        timezone=tz,
        max_notes_per_run=job.max_notes_per_run,
        report_days=job.report_days,
        include_already_reported=job.include_already_reported,
        enabled=job.enabled,
        human_schedule_zh=desc["zh-CN"],
        human_schedule_en=desc["en-US"],
        last_run_at=ensure_utc(job.last_run_at),
        next_run_at=ensure_utc(job.next_run_at),
        last_status=job.last_status,
        last_error=job.last_error,
        created_at=ensure_utc(job.created_at) or datetime.now(UTC),
        updated_at=ensure_utc(job.updated_at) or datetime.now(UTC),
    )


@router.get("", response_model=list[ScheduleJobOut])
async def list_schedules(
    topic_id: OptionalQueryInt = None,
    job_type: OptionalQueryStr = None,
    enabled: OptionalQueryBool = None,
    session: AsyncSession = Depends(get_db),
) -> list[ScheduleJobOut]:
    stmt = select(ScheduleJob).order_by(ScheduleJob.id.desc())
    if job_type is not None:
        stmt = stmt.where(ScheduleJob.job_type == job_type)
    if enabled is not None:
        stmt = stmt.where(ScheduleJob.enabled.is_(enabled))

    jobs = list((await session.execute(stmt)).scalars().all())
    if topic_id is not None:
        jobs = [j for j in jobs if topic_id in j.resolved_topic_ids()]
    topic_name_map = await _load_topic_name_map(session)
    return [_job_to_out(job, topic_name_map) for job in jobs]


@router.post("/preview-cron", response_model=CronPreviewResponse)
async def preview_cron(payload: CronPreviewRequest) -> CronPreviewResponse:
    try:
        expr, _ = validate_cron_and_timezone(payload.cron_expr, payload.timezone)
        desc = describe_cron(expr, payload.timezone)
        next_runs = preview_cron_runs(expr, payload.timezone, count=payload.count)
        return CronPreviewResponse(
            valid=True,
            cron_expr=expr,
            timezone=payload.timezone,
            description_zh=desc["zh-CN"],
            description_en=desc["en-US"],
            next_runs=next_runs,
        )
    except ValueError as exc:
        return CronPreviewResponse(
            valid=False,
            cron_expr=payload.cron_expr,
            timezone=payload.timezone,
            description_zh="Cron 表达式或时区无效",
            description_en="Invalid Cron expression or timezone",
            next_runs=[],
            error=str(exc),
        )


@router.post("", response_model=ScheduleJobOut, status_code=status.HTTP_201_CREATED)
async def create_schedule(
    payload: ScheduleJobCreate,
    session: AsyncSession = Depends(get_db),
) -> ScheduleJobOut:
    raw_ids = payload.topic_ids if payload.topic_ids is not None else ([payload.topic_id] if payload.topic_id is not None else [])
    resolved_ids, topic_name_map = await _resolve_and_validate_topic_ids(session, raw_ids)

    if payload.job_type == "crawl" and not resolved_ids:
        raise HTTPException(
            status_code=422,
            detail="定时采集任务必须至少关联一个监控主题",
        )

    if payload.trigger_type == "cron":
        if not payload.cron_expr:
            raise HTTPException(status_code=422, detail="Cron 触发模式必须填写 cron_expr")
        try:
            validate_cron_and_timezone(payload.cron_expr, payload.timezone)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    else:
        try:
            validate_cron_and_timezone("0 * * * *", payload.timezone)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    now = datetime.now(UTC)
    job = ScheduleJob(
        name=payload.name.strip(),
        job_type=payload.job_type,
        topic_id=resolved_ids[0] if len(resolved_ids) == 1 else None,
        topic_ids_json=resolved_ids,
        trigger_type=payload.trigger_type,
        interval_minutes=payload.interval_minutes if payload.trigger_type == "interval" else None,
        cron_expr=payload.cron_expr.strip() if payload.trigger_type == "cron" and payload.cron_expr else None,
        timezone=payload.timezone.strip() or "Asia/Shanghai",
        max_notes_per_run=payload.max_notes_per_run,
        report_days=payload.report_days,
        include_already_reported=payload.include_already_reported,
        enabled=payload.enabled,
        created_at=now,
        updated_at=now,
    )
    session.add(job)
    await session.flush()
    risk_cfg = await get_risk_control_settings(session)
    crawl_jitter = int(risk_cfg["schedule_jitter_seconds"]) if risk_cfg["enabled"] else 0
    for tid in resolved_ids:
        scheduler_service.remove_topic(tid)
    job.next_run_at = (
        scheduler_service.sync_schedule_job(job, jitter_seconds=crawl_jitter)
        or compute_schedule_next_run(job)
    )
    await session.commit()
    await session.refresh(job)
    return _job_to_out(job, topic_name_map)


@router.patch("/{job_id}", response_model=ScheduleJobOut)
async def update_schedule(
    job_id: int,
    payload: ScheduleJobUpdate,
    session: AsyncSession = Depends(get_db),
) -> ScheduleJobOut:
    job = await session.get(ScheduleJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"ScheduleJob {job_id} not found")

    if payload.name is not None:
        job.name = payload.name.strip()
    if payload.job_type is not None:
        job.job_type = payload.job_type
    if "topic_ids" in payload.model_fields_set:
        resolved_ids, _ = await _resolve_and_validate_topic_ids(
            session, list(payload.topic_ids or [])
        )
        job.topic_ids_json = resolved_ids
        job.topic_id = resolved_ids[0] if len(resolved_ids) == 1 else None
    elif "topic_id" in payload.model_fields_set:
        raw_ids = [payload.topic_id] if payload.topic_id is not None else []
        resolved_ids, _ = await _resolve_and_validate_topic_ids(session, raw_ids)
        job.topic_ids_json = resolved_ids
        job.topic_id = resolved_ids[0] if len(resolved_ids) == 1 else None
    if job.job_type == "crawl" and not job.resolved_topic_ids():
        raise HTTPException(status_code=422, detail="定时采集任务必须至少关联一个监控主题")

    if payload.trigger_type is not None:
        job.trigger_type = payload.trigger_type
    if "interval_minutes" in payload.model_fields_set:
        job.interval_minutes = payload.interval_minutes
    if "cron_expr" in payload.model_fields_set:
        job.cron_expr = payload.cron_expr.strip() if payload.cron_expr else None
    if payload.timezone is not None:
        job.timezone = payload.timezone.strip() or "Asia/Shanghai"
    if "max_notes_per_run" in payload.model_fields_set:
        job.max_notes_per_run = payload.max_notes_per_run
    if payload.report_days is not None:
        job.report_days = payload.report_days
    if payload.include_already_reported is not None:
        job.include_already_reported = payload.include_already_reported
    if payload.enabled is not None:
        job.enabled = payload.enabled

    if job.trigger_type == "cron":
        if not job.cron_expr:
            raise HTTPException(status_code=422, detail="Cron 触发模式必须填写 cron_expr")
        try:
            validate_cron_and_timezone(job.cron_expr, job.timezone)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    elif job.interval_minutes is None:
        job.interval_minutes = 360

    job.updated_at = datetime.now(UTC)
    risk_cfg = await get_risk_control_settings(session)
    crawl_jitter = int(risk_cfg["schedule_jitter_seconds"]) if risk_cfg["enabled"] else 0
    for tid in job.resolved_topic_ids():
        scheduler_service.remove_topic(tid)
    job.next_run_at = scheduler_service.sync_schedule_job(job, jitter_seconds=crawl_jitter)
    await session.commit()
    await session.refresh(job)

    topic_name_map = await _load_topic_name_map(session)
    return _job_to_out(job, topic_name_map)


@router.delete("/{job_id}", response_model=DeleteResponse)
async def delete_schedule(
    job_id: int,
    session: AsyncSession = Depends(get_db),
) -> DeleteResponse:
    job = await session.get(ScheduleJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"ScheduleJob {job_id} not found")
    scheduler_service.remove_schedule_job(job_id)
    await session.delete(job)
    await session.commit()
    return DeleteResponse(deleted=True, id=job_id)


@router.post("/{job_id}/run", response_model=ScheduleRunResponse)
async def run_schedule_now(
    job_id: int,
    session: AsyncSession = Depends(get_db),
) -> ScheduleRunResponse:
    try:
        detail = await scheduler_service.execute_schedule_job(
            session, job_id, trigger_type="manual"
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job = await session.get(ScheduleJob, job_id)
    assert job is not None
    topic_name_map = await _load_topic_name_map(session)
    return ScheduleRunResponse(job=_job_to_out(job, topic_name_map), detail=detail)
