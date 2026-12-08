"""Deduplicated notes explorer and time-series snapshot history endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorRateLimitError,
)
from app.db import get_db
from app.models.entities import Note, NoteSnapshot, TopicNote
from app.models.schemas import (
    NoteDetailResponse,
    NotesListResponse,
    NoteSnapshotOut,
    OptionalQueryBool,
    OptionalQueryFloat,
    OptionalQueryInt,
    OptionalQueryStr,
)
from app.services.crawler import refresh_single_note_by_id
from app.services.media_storage import resolve_local_image_path
from app.services.trends import ensure_utc, load_note_topic_map, note_to_schema

router = APIRouter(prefix="/notes", tags=["notes"])


@router.get("", response_model=NotesListResponse)
async def list_notes(
    topic_id: OptionalQueryInt = None,
    q: OptionalQueryStr = None,
    reported: OptionalQueryBool = None,
    min_heat: OptionalQueryFloat = None,
    sort: Literal[
        "heat",
        "recent",
        "published_desc",
        "published_asc",
        "seen_desc",
        "seen_asc",
    ] = Query(default="heat"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db),
) -> NotesListResponse:
    base_stmt = select(Note)
    if topic_id is not None:
        base_stmt = base_stmt.join(TopicNote, TopicNote.note_id == Note.id).where(
            TopicNote.topic_id == topic_id
        )
        if reported is True:
            base_stmt = base_stmt.where(TopicNote.last_reported_at.is_not(None))
        elif reported is False:
            base_stmt = base_stmt.where(TopicNote.last_reported_at.is_(None))
    else:
        if reported is True:
            base_stmt = base_stmt.where(Note.last_reported_at.is_not(None))
        elif reported is False:
            base_stmt = base_stmt.where(Note.last_reported_at.is_(None))

    if q and q.strip():
        like = f"%{q.strip()}%"
        base_stmt = base_stmt.where(
            or_(
                Note.title.ilike(like),
                Note.content.ilike(like),
                Note.author_name.ilike(like),
                Note.platform_note_id.ilike(like),
            )
        )

    if min_heat is not None:
        base_stmt = base_stmt.where(Note.latest_heat_score >= min_heat)

    count_stmt = select(func.count()).select_from(base_stmt.subquery())
    total = int((await session.execute(count_stmt)).scalar() or 0)

    if sort == "published_desc":
        ordered_stmt = base_stmt.order_by(
            Note.published_at.is_(None),
            Note.published_at.desc(),
            Note.last_seen_at.desc(),
            Note.id.desc(),
        )
    elif sort == "published_asc":
        ordered_stmt = base_stmt.order_by(
            Note.published_at.is_(None),
            Note.published_at.asc(),
            Note.last_seen_at.asc(),
            Note.id.asc(),
        )
    elif sort in ("recent", "seen_desc"):
        ordered_stmt = base_stmt.order_by(Note.last_seen_at.desc(), Note.id.desc())
    elif sort == "seen_asc":
        ordered_stmt = base_stmt.order_by(Note.last_seen_at.asc(), Note.id.asc())
    else:
        ordered_stmt = base_stmt.order_by(
            Note.latest_heat_score.desc(),
            Note.last_seen_at.desc(),
            Note.id.desc(),
        )

    rows = list(
        (await session.execute(ordered_stmt.offset(offset).limit(limit))).scalars().all()
    )
    topic_map = await load_note_topic_map(session, [n.id for n in rows])
    items = [note_to_schema(n, topic_map.get(n.id)) for n in rows]
    return NotesListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/by-platform/{platform_note_id}", response_model=NoteDetailResponse)
async def get_note_detail_by_platform_id(
    platform_note_id: str,
    platform: str = Query(default="xiaohongshu"),
    session: AsyncSession = Depends(get_db),
) -> NoteDetailResponse:
    stmt = (
        select(Note)
        .where(
            Note.platform == platform,
            Note.platform_note_id == platform_note_id,
        )
        .order_by(Note.id.desc())
        .limit(1)
    )
    note = (await session.execute(stmt)).scalar_one_or_none()
    if note is None:
        raise HTTPException(
            status_code=404,
            detail=f"Note {platform}:{platform_note_id} not found",
        )
    return await get_note_detail(note.id, session=session)


@router.get("/{note_id}", response_model=NoteDetailResponse)
async def get_note_detail(
    note_id: int,
    session: AsyncSession = Depends(get_db),
) -> NoteDetailResponse:
    note = await session.get(Note, note_id)
    if note is None:
        raise HTTPException(status_code=404, detail=f"Note {note_id} not found")

    topic_map = await load_note_topic_map(session, [note.id])
    snap_rows = list(
        (
            await session.execute(
                select(NoteSnapshot)
                .where(NoteSnapshot.note_id == note.id)
                .order_by(NoteSnapshot.captured_at.asc())
            )
        )
        .scalars()
        .all()
    )
    snapshots = [
        NoteSnapshotOut(
            id=s.id,
            note_id=s.note_id,
            crawl_run_id=s.crawl_run_id,
            keyword=s.keyword,
            likes=s.likes,
            collects=s.collects,
            comments=s.comments,
            shares=s.shares,
            heat_score=s.heat_score,
            captured_at=ensure_utc(s.captured_at) or datetime.now(UTC),
        )
        for s in snap_rows
    ]
    return NoteDetailResponse(
        note=note_to_schema(note, topic_map.get(note.id)),
        snapshots=snapshots,
    )


@router.get("/{note_id}/images/{image_index}")
async def get_note_local_image(
    note_id: int,
    image_index: int,
    session: AsyncSession = Depends(get_db),
) -> FileResponse:
    note = await session.get(Note, note_id)
    if note is None:
        raise HTTPException(status_code=404, detail=f"Note {note_id} not found")

    matched = next(
        (
            item
            for item in (note.local_images_json or [])
            if isinstance(item, dict) and int(item.get("index", -1)) == image_index
        ),
        None,
    )
    if matched is None:
        raise HTTPException(status_code=404, detail=f"Image {image_index} not found for note {note_id}")

    file_path = resolve_local_image_path(str(matched.get("rel_path") or ""))
    if file_path is None:
        raise HTTPException(status_code=404, detail="Local image file missing on disk")

    return FileResponse(
        path=file_path,
        media_type=str(matched.get("mime_type") or "image/webp"),
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.post("/{note_id}/refresh", response_model=NoteDetailResponse)
async def refresh_note_detail(
    note_id: int,
    force_images: bool = Query(default=False),
    session: AsyncSession = Depends(get_db),
) -> NoteDetailResponse:
    try:
        note = await refresh_single_note_by_id(
            session,
            note_id,
            force_images=force_images,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConnectorAuthError as exc:
        raise HTTPException(status_code=400, detail=f"平台凭证无效或已过期：{exc}") from exc
    except ConnectorRateLimitError as exc:
        raise HTTPException(status_code=429, detail=f"触发小红书风控限流：{exc}") from exc
    except ConnectorError as exc:
        raise HTTPException(status_code=502, detail=f"拉取笔记详情失败：{exc}") from exc

    return await get_note_detail(note.id, session=session)
