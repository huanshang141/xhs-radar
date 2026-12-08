"""Health and Overview endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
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
    LLMUsageAnalyticsResponse,
    LLMUsageDailyOut,
    LLMUsageModelOut,
    OverviewResponse,
    PlatformCredentialOut,
    SystemAlertOut,
    mask_cookie_preview,
    mask_secret,
)
from app.notifications.html_renderer import to_beijing_dt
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


@router.get("/api/v1/overview/llm-usage", response_model=LLMUsageAnalyticsResponse, tags=["overview"])
async def get_llm_usage_analytics(
    days: int = Query(default=30, ge=1, le=365),
    session: AsyncSession = Depends(get_db),
) -> LLMUsageAnalyticsResponse:
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=days)
    rows = list(
        (
            await session.execute(
                select(Report)
                .where(Report.created_at >= cutoff)
                .order_by(Report.created_at.asc(), Report.id.asc())
            )
        )
        .scalars()
        .all()
    )

    total_reports = len(rows)
    reports_with_usage = 0
    total_prompt = 0
    total_completion = 0
    total_tokens = 0
    total_images_sent = 0
    total_images_resized = 0

    model_acc: dict[str, dict[str, int]] = {}
    daily_acc: dict[str, dict[str, int]] = {}

    for rep in rows:
        meta = (rep.structured_json or {}).get("analysis_meta")
        meta_dict = meta if isinstance(meta, dict) else {}
        usage = meta_dict.get("llm_usage")
        usage_dict = usage if isinstance(usage, dict) else None

        imgs_sent = int(meta_dict.get("images_sent_count") or 0)
        imgs_resized = int(meta_dict.get("images_resized_count") or 0)
        total_images_sent += imgs_sent
        total_images_resized += imgs_resized

        p_tok = int(usage_dict.get("prompt_tokens") or 0) if usage_dict else 0
        c_tok = int(usage_dict.get("completion_tokens") or 0) if usage_dict else 0
        t_tok = int(usage_dict.get("total_tokens") or (p_tok + c_tok)) if usage_dict else 0
        if usage_dict is not None:
            reports_with_usage += 1
            total_prompt += p_tok
            total_completion += c_tok
            total_tokens += t_tok

        model_key = str(rep.llm_model or "unknown")
        m_bucket = model_acc.setdefault(
            model_key,
            {"reports": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )
        m_bucket["reports"] += 1
        m_bucket["prompt_tokens"] += p_tok
        m_bucket["completion_tokens"] += c_tok
        m_bucket["total_tokens"] += t_tok

        day_key = to_beijing_dt(ensure_utc(rep.created_at) or now).strftime("%Y-%m-%d")
        d_bucket = daily_acc.setdefault(
            day_key,
            {
                "reports": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "images_sent": 0,
            },
        )
        d_bucket["reports"] += 1
        d_bucket["prompt_tokens"] += p_tok
        d_bucket["completion_tokens"] += c_tok
        d_bucket["total_tokens"] += t_tok
        d_bucket["images_sent"] += imgs_sent

    by_model = [
        LLMUsageModelOut(model=m, **vals)
        for m, vals in sorted(model_acc.items(), key=lambda kv: kv[1]["total_tokens"], reverse=True)
    ]
    daily = [
        LLMUsageDailyOut(date=d, **vals)
        for d, vals in sorted(daily_acc.items(), key=lambda kv: kv[0])
    ]

    return LLMUsageAnalyticsResponse(
        days=days,
        total_reports=total_reports,
        reports_with_usage=reports_with_usage,
        total_prompt_tokens=total_prompt,
        total_completion_tokens=total_completion,
        total_tokens=total_tokens,
        total_images_sent=total_images_sent,
        total_images_resized=total_images_resized,
        by_model=by_model,
        daily=daily,
    )
