"""Health and Overview endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import db_health_check, get_db
from app.models.entities import (
    CrawlRun,
    LLMProvider,
    Note,
    PlatformCredential,
    Report,
    Topic,
)
from app.models.schemas import (
    CrawlRunOut,
    HealthResponse,
    LLMProviderOut,
    OverviewResponse,
    PlatformCredentialOut,
    SystemAlertOut,
    mask_cookie_preview,
    mask_secret,
)
from app.services.alerts import get_active_system_alerts
from app.services.scheduler import scheduler_service
from app.services.trends import ensure_utc, load_note_topic_map, note_to_schema

router = APIRouter()


@router.get("/healthz", response_model=HealthResponse, tags=["health"])
async def healthz() -> HealthResponse:
    settings = get_settings()
    try:
        ok = await db_health_check()
        db_status = "ok" if ok else "error"
    except Exception:
        db_status = "error"
    return HealthResponse(
        status="ok" if db_status == "ok" else "degraded",
        db=db_status,
        scheduler=scheduler_service.status_str(),
        version=settings.APP_VERSION,
    )


@router.get("/api/v1/alerts", response_model=list[SystemAlertOut], tags=["health"])
async def list_system_alerts(session: AsyncSession = Depends(get_db)) -> list[SystemAlertOut]:
    rows = await get_active_system_alerts(session)
    return [SystemAlertOut(**row) for row in rows]


@router.get("/api/v1/overview", response_model=OverviewResponse, tags=["overview"])
async def get_overview(session: AsyncSession = Depends(get_db)) -> OverviewResponse:
    total_notes = int((await session.execute(select(func.count(Note.id)))).scalar() or 0)
    active_topics = int(
        (
            await session.execute(
                select(func.count(Topic.id)).where(Topic.enabled.is_(True))
            )
        ).scalar()
        or 0
    )
    total_runs = int((await session.execute(select(func.count(CrawlRun.id)))).scalar() or 0)
    total_reports = int((await session.execute(select(func.count(Report.id)))).scalar() or 0)
    avg_heat_raw = (await session.execute(select(func.avg(Note.latest_heat_score)))).scalar()
    avg_heat_score = round(float(avg_heat_raw or 0.0), 2)

    runs_rows = (
        await session.execute(
            select(CrawlRun, Topic.name)
            .join(Topic, Topic.id == CrawlRun.topic_id)
            .order_by(CrawlRun.started_at.desc())
            .limit(8)
        )
    ).all()
    recent_runs = [
        CrawlRunOut(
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
            started_at=ensure_utc(run.started_at) or run.started_at,
            finished_at=ensure_utc(run.finished_at),
        )
        for run, topic_name in runs_rows
    ]

    top_note_rows = list(
        (
            await session.execute(
                select(Note).order_by(Note.latest_heat_score.desc()).limit(6)
            )
        )
        .scalars()
        .all()
    )
    topic_map = await load_note_topic_map(session, [n.id for n in top_note_rows])
    top_notes = [note_to_schema(n, topic_map.get(n.id)) for n in top_note_rows]

    llm = (
        await session.execute(
            select(LLMProvider)
            .where(LLMProvider.is_active.is_(True))
            .order_by(LLMProvider.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    active_llm = (
        LLMProviderOut(
            id=llm.id,
            name=llm.name,
            provider_type=llm.provider_type,
            base_url=llm.base_url,
            api_key_masked=mask_secret(llm.api_key),
            model=llm.model,
            temperature=llm.temperature,
            max_tokens=llm.max_tokens,
            timeout_seconds=llm.timeout_seconds,
            is_active=llm.is_active,
            last_tested_at=ensure_utc(llm.last_tested_at),
            last_test_status=llm.last_test_status,
            created_at=ensure_utc(llm.created_at) or llm.created_at,
            updated_at=ensure_utc(llm.updated_at) or llm.updated_at,
        )
        if llm is not None
        else None
    )

    cred = (
        await session.execute(
            select(PlatformCredential)
            .where(PlatformCredential.is_active.is_(True))
            .order_by(PlatformCredential.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    active_credential = (
        PlatformCredentialOut(
            id=cred.id,
            name=cred.name,
            platform=cred.platform,
            auth_type=cred.auth_type,
            cookie_preview=mask_cookie_preview(cred.cookie_str),
            header_keys=list((cred.headers_json or {}).keys()),
            is_active=cred.is_active,
            status=cred.status,
            last_verified_at=ensure_utc(cred.last_verified_at),
            last_error=cred.last_error,
            created_at=ensure_utc(cred.created_at) or cred.created_at,
            updated_at=ensure_utc(cred.updated_at) or cred.updated_at,
        )
        if cred is not None
        else None
    )

    return OverviewResponse(
        total_notes=total_notes,
        active_topics=active_topics,
        total_runs=total_runs,
        total_reports=total_reports,
        avg_heat_score=avg_heat_score,
        recent_runs=recent_runs,
        top_notes=top_notes,
        active_llm=active_llm,
        active_credential=active_credential,
    )
