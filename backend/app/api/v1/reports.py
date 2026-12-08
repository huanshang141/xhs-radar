"""Periodic report generation, retrieval, and push notification dispatch endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.llm.base import LLMError
from app.models.entities import Report, ReportGenerationTask
from app.models.schemas import (
    OptionalQueryInt,
    ReportDispatchRequest,
    ReportDispatchResponse,
    ReportGenerateRequest,
    ReportOut,
    ReportTaskOut,
)
from app.services.report_tasks import enqueue_report_task, report_task_to_schema
from app.services.reporting import (
    NoCandidateNotesError,
    dispatch_report,
    generate_report,
    report_to_schema,
)

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("", response_model=list[ReportOut])
async def list_reports(
    topic_id: OptionalQueryInt = None,
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
) -> list[ReportOut]:
    stmt = select(Report).order_by(Report.created_at.desc(), Report.id.desc()).limit(limit)
    if topic_id is not None:
        stmt = stmt.where(Report.topic_id == topic_id)
    rows = list((await session.execute(stmt)).scalars().all())
    return [await report_to_schema(session, r, include_items=False) for r in rows]


@router.get("/tasks", response_model=list[ReportTaskOut])
async def list_report_tasks(
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
) -> list[ReportTaskOut]:
    stmt = (
        select(ReportGenerationTask)
        .order_by(ReportGenerationTask.created_at.desc(), ReportGenerationTask.id.desc())
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    return [report_task_to_schema(r) for r in rows]


@router.get("/tasks/{task_id}", response_model=ReportTaskOut)
async def get_report_task(
    task_id: int,
    session: AsyncSession = Depends(get_db),
) -> ReportTaskOut:
    task = await session.get(ReportGenerationTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Report generation task {task_id} not found")
    return report_task_to_schema(task)


@router.post("/generate-async", response_model=ReportTaskOut, status_code=status.HTTP_202_ACCEPTED)
async def create_report_async(
    payload: ReportGenerateRequest,
    session: AsyncSession = Depends(get_db),
) -> ReportTaskOut:
    try:
        task = await enqueue_report_task(session, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return report_task_to_schema(task)


@router.get("/{report_id}", response_model=ReportOut)
async def get_report(
    report_id: int,
    session: AsyncSession = Depends(get_db),
) -> ReportOut:
    report = await session.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")
    return await report_to_schema(session, report, include_items=True)


@router.post("/generate", response_model=ReportOut, status_code=status.HTTP_201_CREATED)
async def create_report(
    payload: ReportGenerateRequest,
    session: AsyncSession = Depends(get_db),
) -> ReportOut:
    try:
        report = await generate_report(
            session,
            topic_id=payload.topic_id,
            days=payload.days,
            include_already_reported=payload.include_already_reported,
            channel_ids=payload.channel_ids,
            dry_run=payload.dry_run,
            allow_extractive_fallback=payload.allow_extractive_fallback,
            custom_prompt_override=payload.custom_prompt_override,
            include_images=payload.include_images,
            include_comments=payload.include_comments,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except NoCandidateNotesError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return await report_to_schema(session, report, include_items=True)


@router.post("/{report_id}/dispatch", response_model=ReportDispatchResponse)
async def dispatch_existing_report(
    report_id: int,
    payload: ReportDispatchRequest | None = None,
    session: AsyncSession = Depends(get_db),
) -> ReportDispatchResponse:
    report = await session.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")

    req = payload or ReportDispatchRequest()
    results = await dispatch_report(
        session,
        report,
        channel_ids=req.channel_ids,
        dry_run=req.dry_run,
    )
    await session.commit()
    await session.refresh(report)
    out = await report_to_schema(session, report, include_items=True)
    return ReportDispatchResponse(report=out, results=results)
