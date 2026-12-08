"""Deterministic engagement heat score and time-bucket trend analytics."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Note, NoteSnapshot, TopicNote
from app.models.schemas import (
    KeywordTrendItem,
    NoteImageOut,
    NoteOut,
    TrendBucketPoint,
    TrendsResponse,
    TrendSummaryMetrics,
)


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_heat_score(
    *,
    likes: int,
    collects: int,
    comments: int,
    shares: int,
    published_at: datetime | None = None,
    reference_time: datetime | None = None,
) -> float:
    """Compute weighted engagement heat score with optional recency decay."""
    raw_engagement = (
        1.0 * max(likes, 0)
        + 2.0 * max(collects, 0)
        + 3.0 * max(comments, 0)
        + 4.0 * max(shares, 0)
    )
    pub_utc = ensure_utc(published_at)
    if pub_utc is not None:
        ref_utc = ensure_utc(reference_time) or datetime.now(UTC)
        age_hours = max((ref_utc - pub_utc).total_seconds() / 3600.0, 1.0)
        recency_factor = 1.0 / ((1.0 + age_hours / 72.0) ** 0.35)
    else:
        recency_factor = 1.0
    return round(max(raw_engagement * recency_factor, 0.0), 2)


def note_to_schema(note: Note, topic_ids: list[int] | None = None) -> NoteOut:
    from app.connectors.xiaohongshu import _extract_image_urls

    resolved_topics = topic_ids if topic_ids is not None else (
        [note.primary_topic_id] if note.primary_topic_id is not None else []
    )
    image_urls = list(note.image_urls_json or [])
    if not image_urls and isinstance(note.raw_payload_json, dict):
        raw_card = note.raw_payload_json.get("note_card")
        if isinstance(raw_card, dict):
            image_urls = _extract_image_urls(raw_card)

    local_images: list[NoteImageOut] = []
    for item in note.local_images_json or []:
        if not isinstance(item, dict):
            continue
        idx = item.get("index")
        if idx is None:
            continue
        local_images.append(
            NoteImageOut(
                index=int(idx),
                url=f"/api/v1/notes/{note.id}/images/{int(idx)}",
                mime_type=str(item.get("mime_type") or "image/webp"),
                size_bytes=int(item.get("size_bytes") or 0),
                source_url=item.get("source_url"),
            )
        )

    return NoteOut(
        id=note.id,
        platform=note.platform,
        platform_note_id=note.platform_note_id,
        primary_topic_id=note.primary_topic_id,
        topic_ids=resolved_topics,
        matched_keywords=list(note.matched_keywords_json or []),
        title=note.title,
        content=note.content,
        note_type=note.note_type,
        author_id=note.author_id,
        author_name=note.author_name,
        note_url=note.note_url,
        cover_url=note.cover_url,
        image_urls=image_urls,
        local_images=local_images,
        top_comments=list(note.top_comments_json or []),
        tags=list(note.tags_json or []),
        published_at=ensure_utc(note.published_at),
        latest_likes=note.latest_likes,
        latest_collects=note.latest_collects,
        latest_comments=note.latest_comments,
        latest_shares=note.latest_shares,
        latest_heat_score=note.latest_heat_score,
        heat_delta=note.heat_delta,
        first_seen_at=ensure_utc(note.first_seen_at) or datetime.now(UTC),
        last_seen_at=ensure_utc(note.last_seen_at) or datetime.now(UTC),
        last_reported_at=ensure_utc(note.last_reported_at),
    )


async def load_note_topic_map(
    session: AsyncSession, note_ids: list[int]
) -> dict[int, list[int]]:
    if not note_ids:
        return {}
    stmt = select(TopicNote.note_id, TopicNote.topic_id).where(
        TopicNote.note_id.in_(note_ids)
    )
    rows = (await session.execute(stmt)).all()
    mapping: dict[int, list[int]] = defaultdict(list)
    for note_id, tid in rows:
        if tid not in mapping[note_id]:
            mapping[note_id].append(tid)
    return mapping


async def compute_trends(
    session: AsyncSession,
    *,
    topic_id: int | None = None,
    days: int = 14,
    bucket: Literal["day", "hour"] = "day",
) -> TrendsResponse:
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=max(days, 1))

    # 1. Load notes in scope
    if topic_id is not None:
        note_stmt = (
            select(Note, TopicNote.matched_keywords_json)
            .join(TopicNote, TopicNote.note_id == Note.id)
            .where(TopicNote.topic_id == topic_id, Note.last_seen_at >= cutoff)
        )
        note_rows = (await session.execute(note_stmt)).all()
        notes = [row[0] for row in note_rows]
        topic_keywords_by_note = {row[0].id: list(row[1] or []) for row in note_rows}
    else:
        note_stmt = select(Note).where(Note.last_seen_at >= cutoff)
        notes = list((await session.execute(note_stmt)).scalars().all())
        topic_keywords_by_note = {n.id: list(n.matched_keywords_json or []) for n in notes}

    note_ids = [n.id for n in notes]
    topic_map = await load_note_topic_map(session, note_ids)

    # 2. Load snapshots in time window
    if note_ids:
        snap_stmt = (
            select(NoteSnapshot)
            .where(
                NoteSnapshot.note_id.in_(note_ids),
                NoteSnapshot.captured_at >= cutoff,
            )
            .order_by(NoteSnapshot.captured_at.asc())
        )
        snapshots = list((await session.execute(snap_stmt)).scalars().all())
    else:
        snapshots = []

    bucket_fmt = "%Y-%m-%d %H:00" if bucket == "hour" else "%Y-%m-%d"
    bucket_groups: dict[str, list[NoteSnapshot]] = defaultdict(list)
    for snap in snapshots:
        cap = ensure_utc(snap.captured_at) or now
        key = cap.strftime(bucket_fmt)
        bucket_groups[key].append(snap)

    series: list[TrendBucketPoint] = []
    for key in sorted(bucket_groups.keys()):
        snaps = bucket_groups[key]
        unique_note_ids = {s.note_id for s in snaps}
        heats = [float(s.heat_score) for s in snaps]
        total_eng = sum(
            s.likes + s.collects + s.comments + s.shares for s in snaps
        )
        series.append(
            TrendBucketPoint(
                bucket=key,
                note_count=len(unique_note_ids),
                snapshot_count=len(snaps),
                avg_heat_score=round(sum(heats) / len(heats), 2) if heats else 0.0,
                max_heat_score=round(max(heats), 2) if heats else 0.0,
                total_engagement=total_eng,
            )
        )

    # 3. Keyword breakdown
    kw_notes: dict[str, list[Note]] = defaultdict(list)
    for note in notes:
        kws = topic_keywords_by_note.get(note.id) or list(note.matched_keywords_json or [])
        if not kws:
            kw_notes["(untagged)"].append(note)
        else:
            for kw in kws:
                kw_notes[kw].append(note)

    keyword_breakdown: list[KeywordTrendItem] = []
    for kw, kw_list in kw_notes.items():
        heats = [float(n.latest_heat_score) for n in kw_list]
        keyword_breakdown.append(
            KeywordTrendItem(
                keyword=kw,
                note_count=len(kw_list),
                avg_heat_score=round(sum(heats) / len(heats), 2) if heats else 0.0,
                max_heat_score=round(max(heats), 2) if heats else 0.0,
            )
        )
    keyword_breakdown.sort(key=lambda item: (item.avg_heat_score, item.note_count), reverse=True)

    # 4. Rising notes leaderboard
    rising_sorted = sorted(
        notes,
        key=lambda n: (n.heat_delta, n.latest_heat_score),
        reverse=True,
    )[:20]
    rising_notes = [
        note_to_schema(n, topic_map.get(n.id)) for n in rising_sorted
    ]

    # 5. Summary metrics
    if notes:
        all_heats = [float(n.latest_heat_score) for n in notes]
        all_deltas = [float(n.heat_delta) for n in notes]
        summary_metrics = TrendSummaryMetrics(
            total_notes=len(notes),
            avg_heat_score=round(sum(all_heats) / len(all_heats), 2),
            top_heat_score=round(max(all_heats), 2),
            avg_heat_delta=round(sum(all_deltas) / len(all_deltas), 2),
        )
    else:
        summary_metrics = TrendSummaryMetrics(
            total_notes=0,
            avg_heat_score=0.0,
            top_heat_score=0.0,
            avg_heat_delta=0.0,
        )

    return TrendsResponse(
        series=series,
        keyword_breakdown=keyword_breakdown,
        rising_notes=rising_notes,
        summary_metrics=summary_metrics,
    )
