"""Deduplication upsert service for notes, topic_notes, and note_snapshots."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base import NormalizedNote
from app.models.entities import CrawlRun, Note, NoteSnapshot, Topic, TopicNote
from app.services.trends import compute_heat_score


def _merge_ordered(existing: list[str] | None, incoming: list[str] | None) -> list[str]:
    merged: list[str] = []
    for item in list(existing or []) + list(incoming or []):
        cleaned = str(item).strip()
        if cleaned and cleaned not in merged:
            merged.append(cleaned)
    return merged


async def upsert_notes_for_topic(
    session: AsyncSession,
    *,
    topic: Topic,
    crawl_run: CrawlRun,
    normalized_notes: list[NormalizedNote],
    captured_at: datetime | None = None,
) -> tuple[int, int]:
    """Upsert normalized notes into canonical `notes`, `topic_notes`, and `note_snapshots`.

    Uses SQLite `ON CONFLICT DO NOTHING` before `SELECT`/`UPDATE` so concurrent sessions
    ingesting the same `(platform, platform_note_id)` never raise `IntegrityError`.

    Returns `(notes_new, notes_updated)`.
    """
    now = captured_at or datetime.now(UTC)
    notes_new = 0
    notes_updated = 0

    # Collapse duplicates within the same crawl batch first while preserving all matched keywords
    dedup_batch: dict[tuple[str, str], NormalizedNote] = {}
    batch_keywords: dict[tuple[str, str], list[str]] = {}
    for item in normalized_notes:
        key = (item.platform, item.platform_note_id)
        if key not in dedup_batch:
            dedup_batch[key] = item.model_copy()
            batch_keywords[key] = [item.matched_keyword] if item.matched_keyword else []
        else:
            existing_item = dedup_batch[key]
            if item.matched_keyword and item.matched_keyword not in batch_keywords[key]:
                batch_keywords[key].append(item.matched_keyword)
            if len(item.content) > len(existing_item.content):
                existing_item.content = item.content
            if len(item.title) > len(existing_item.title):
                existing_item.title = item.title
            if item.xsec_token and not existing_item.xsec_token:
                existing_item.xsec_token = item.xsec_token
            if item.cover_url and not existing_item.cover_url:
                existing_item.cover_url = item.cover_url
            if item.image_urls:
                if len(item.image_urls) >= len(existing_item.image_urls):
                    existing_item.image_urls = _merge_ordered(item.image_urls, existing_item.image_urls)
                else:
                    existing_item.image_urls = _merge_ordered(existing_item.image_urls, item.image_urls)
            if item.local_images and not existing_item.local_images:
                existing_item.local_images = list(item.local_images)
            if item.published_at and (
                existing_item.published_at is None
                or (item.published_at_is_exact and not existing_item.published_at_is_exact)
            ):
                existing_item.published_at = item.published_at
                existing_item.published_at_is_exact = item.published_at_is_exact
            if item.tags:
                existing_item.tags = _merge_ordered(existing_item.tags, item.tags)
            if item.raw_payload and not existing_item.raw_payload:
                existing_item.raw_payload = item.raw_payload
            existing_item.likes = max(existing_item.likes, item.likes)
            existing_item.collects = max(existing_item.collects, item.collects)
            existing_item.comments = max(existing_item.comments, item.comments)
            existing_item.shares = max(existing_item.shares, item.shares)

    for (platform, platform_note_id), item in dedup_batch.items():
        kws = batch_keywords[(platform, platform_note_id)]
        heat = compute_heat_score(
            likes=item.likes,
            collects=item.collects,
            comments=item.comments,
            shares=item.shares,
            published_at=item.published_at,
            reference_time=now,
        )

        # Atomic insert-or-ignore first to prevent concurrent SELECT->INSERT IntegrityError races
        insert_note_stmt = (
            sqlite_insert(Note)
            .values(
                platform=platform,
                platform_note_id=platform_note_id,
                primary_topic_id=topic.id,
                matched_keywords_json=kws,
                title=item.title or "",
                content=item.content or "",
                note_type=item.note_type or "normal",
                author_id=item.author_id,
                author_name=item.author_name,
                note_url=item.note_url,
                xsec_token=item.xsec_token,
                cover_url=item.cover_url,
                image_urls_json=list(item.image_urls or []),
                local_images_json=list(item.local_images or []),
                tags_json=list(item.tags or []),
                published_at=item.published_at,
                latest_likes=item.likes,
                latest_collects=item.collects,
                latest_comments=item.comments,
                latest_shares=item.shares,
                latest_heat_score=heat,
                heat_delta=0.0,
                first_seen_at=now,
                last_seen_at=now,
                raw_payload_json=item.raw_payload or {},
            )
            .on_conflict_do_nothing(index_elements=["platform", "platform_note_id"])
        )
        insert_res = await session.execute(insert_note_stmt)
        inserted_new = (insert_res.rowcount or 0) > 0

        note = (
            await session.execute(
                select(Note).where(
                    Note.platform == platform,
                    Note.platform_note_id == platform_note_id,
                )
            )
        ).scalar_one()

        if inserted_new:
            notes_new += 1
        else:
            prev_heat = float(note.latest_heat_score or 0.0)
            note.matched_keywords_json = _merge_ordered(note.matched_keywords_json, kws)
            if item.title:
                note.title = item.title
            if item.content:
                note.content = item.content
            if item.note_type:
                note.note_type = item.note_type
            if item.author_id:
                note.author_id = item.author_id
            if item.author_name:
                note.author_name = item.author_name
            if item.note_url:
                note.note_url = item.note_url
            if item.xsec_token:
                note.xsec_token = item.xsec_token
            if item.cover_url:
                note.cover_url = item.cover_url
            if item.image_urls:
                existing_urls = list(note.image_urls_json or [])
                if not existing_urls or len(item.image_urls) >= len(existing_urls):
                    note.image_urls_json = list(dict.fromkeys(item.image_urls))
                else:
                    note.image_urls_json = _merge_ordered(existing_urls, item.image_urls)
            if item.local_images:
                note.local_images_json = list(item.local_images)
            if item.tags:
                note.tags_json = _merge_ordered(note.tags_json, item.tags)
            if item.published_at and (note.published_at is None or item.published_at_is_exact):
                note.published_at = item.published_at
            if item.raw_payload:
                note.raw_payload_json = item.raw_payload
            if note.primary_topic_id is None:
                note.primary_topic_id = topic.id

            note.latest_likes = item.likes
            note.latest_collects = item.collects
            note.latest_comments = item.comments
            note.latest_shares = item.shares
            note.latest_heat_score = heat
            note.heat_delta = round(heat - prev_heat, 2)
            note.last_seen_at = now
            notes_updated += 1

        # Atomic TopicNote upsert
        insert_tn_stmt = (
            sqlite_insert(TopicNote)
            .values(
                topic_id=topic.id,
                note_id=note.id,
                matched_keywords_json=kws,
                first_matched_at=now,
                last_matched_at=now,
            )
            .on_conflict_do_nothing(index_elements=["topic_id", "note_id"])
        )
        tn_res = await session.execute(insert_tn_stmt)
        if (tn_res.rowcount or 0) == 0:
            topic_note = (
                await session.execute(
                    select(TopicNote).where(
                        TopicNote.topic_id == topic.id,
                        TopicNote.note_id == note.id,
                    )
                )
            ).scalar_one()
            topic_note.matched_keywords_json = _merge_ordered(
                topic_note.matched_keywords_json, kws
            )
            topic_note.last_matched_at = now

        # Append time-series snapshot
        snapshot = NoteSnapshot(
            note_id=note.id,
            crawl_run_id=crawl_run.id,
            keyword=kws[0] if kws else None,
            likes=item.likes,
            collects=item.collects,
            comments=item.comments,
            shares=item.shares,
            heat_score=heat,
            captured_at=now,
        )
        session.add(snapshot)

    await session.flush()
    return notes_new, notes_updated
