"""Crawl run history endpoint."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.entities import CrawlRun, Topic
from app.models.schemas import CrawlRunOut, OptionalQueryInt
from app.services.trends import ensure_utc

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("", response_model=list[CrawlRunOut])
async def list_runs(
    topic_id: OptionalQueryInt = None,
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
) -> list[CrawlRunOut]:
    stmt = (
        select(CrawlRun, Topic.name)
        .join(Topic, Topic.id == CrawlRun.topic_id)
        .order_by(CrawlRun.started_at.desc(), CrawlRun.id.desc())
        .limit(limit)
    )
    if topic_id is not None:
        stmt = stmt.where(CrawlRun.topic_id == topic_id)

    rows = (await session.execute(stmt)).all()
    return [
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
            started_at=ensure_utc(run.started_at) or datetime.now(UTC),
            finished_at=ensure_utc(run.finished_at),
        )
        for run, topic_name in rows
    ]
