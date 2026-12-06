"""Deduplicated notes explorer and time-series snapshot history endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.services.trends import ensure_utc, load_note_topic_map, note_to_schema

router = APIRouter(prefix="/notes", tags=["notes"])


@router.get("", response_model=NotesListResponse)
async def list_notes(
    topic_id: OptionalQueryInt = None,
    q: OptionalQueryStr = None,
    reported: OptionalQueryBool = None,
    min_heat: OptionalQueryFloat = None,
    sort: Literal["heat", "recent"] = Query(default="heat"),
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

    if sort == "recent":
        ordered_stmt = base_stmt.order_by(Note.last_seen_at.desc(), Note.id.desc())
    else:
        ordered_stmt = base_stmt.order_by(Note.latest_heat_score.desc(), Note.last_seen_at.desc())

    rows = list(
        (await session.execute(ordered_stmt.offset(offset).limit(limit))).scalars().all()
    )
    topic_map = await load_note_topic_map(session, [n.id for n in rows])
    items = [note_to_schema(n, topic_map.get(n.id)) for n in rows]
    return NotesListResponse(items=items, total=total, limit=limit, offset=offset)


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
