"""Heat trend analytics endpoint."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.schemas import OptionalQueryInt, TrendsResponse
from app.services.trends import compute_trends

router = APIRouter(prefix="/trends", tags=["trends"])


@router.get("", response_model=TrendsResponse)
async def get_trends(
    topic_id: OptionalQueryInt = None,
    days: int = Query(default=14, ge=1, le=365),
    bucket: Literal["day", "hour"] = Query(default="day"),
    session: AsyncSession = Depends(get_db),
) -> TrendsResponse:
    return await compute_trends(
        session,
        topic_id=topic_id,
        days=days,
        bucket=bucket,
    )
