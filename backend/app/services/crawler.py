"""Topic crawl execution service with per-topic locking, unlocked I/O, and detail fallback."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base import CredentialContext, NormalizedNote
from app.connectors.registry import ConnectorRegistry
from app.models.entities import CrawlRun, PlatformCredential, Topic
from app.services.dedup import upsert_notes_for_topic

_topic_locks: dict[int, asyncio.Lock] = {}
_db_write_lock = asyncio.Lock()


def _get_topic_lock(topic_id: int) -> asyncio.Lock:
    lock = _topic_locks.get(topic_id)
    if lock is None:
        lock = asyncio.Lock()
        _topic_locks[topic_id] = lock
    return lock


def release_topic_lock(topic_id: int) -> None:
    """Prune per-topic lock entry when a topic is deleted."""
    lock = _topic_locks.get(topic_id)
    if lock is not None and not lock.locked():
        _topic_locks.pop(topic_id, None)


async def build_credential_context(
    session: AsyncSession,
    platform: str,
) -> CredentialContext:
    stmt = (
        select(PlatformCredential)
        .where(
            PlatformCredential.platform == platform,
            PlatformCredential.is_active.is_(True),
        )
        .order_by(PlatformCredential.id.desc())
        .limit(1)
    )
    cred = (await session.execute(stmt)).scalar_one_or_none()
    if cred is None:
        return CredentialContext()
    return CredentialContext(
        cookie_str=cred.cookie_str or "",
        headers=dict(cred.headers_json or {}),
        auth_type=cred.auth_type,
    )


async def crawl_topic_by_id(
    session: AsyncSession,
    topic_id: int,
    *,
    trigger_type: str = "manual",
    registry: ConnectorRegistry | None = None,
    max_notes_override: int | None = None,
) -> tuple[CrawlRun, int, int]:
    from app.connectors import default_connector_registry

    topic = await session.get(Topic, topic_id)
    if topic is None:
        raise LookupError(f"Topic {topic_id} not found")

    reg = registry or default_connector_registry
    lock = _get_topic_lock(topic_id)

    async with lock:
        # Phase 1: Create and commit initial `running` CrawlRun so NO SQLite write lock
        # is held across slow network I/O calls.
        async with _db_write_lock:
            started_at = datetime.now(UTC)
            topic = await session.get(Topic, topic_id)
            if topic is None:
                raise LookupError(f"Topic {topic_id} not found")
            topic_platform = topic.platform
            topic_mode = topic.connector_mode
            keywords = [kw for kw in (topic.keywords_json or []) if str(kw).strip()]
            max_notes = max(int(max_notes_override or topic.max_notes_per_run or 20), 1)
            cred_ctx = await build_credential_context(session, topic_platform)

            run = CrawlRun(
                topic_id=topic.id,
                platform=topic_platform,
                trigger_type=trigger_type,
                status="running",
                started_at=started_at,
            )
            session.add(run)
            await session.commit()
            await session.refresh(run)
            run_id = run.id

        # Phase 2: Perform network retrieval completely outside any SQLite write transaction/lock.
        try:
            connector = reg.get(topic_platform, topic_mode)
        except Exception as exc:
            async with _db_write_lock:
                run_row = await session.get(CrawlRun, run_id)
                assert run_row is not None
                run_row.status = "failed"
                run_row.error_message = str(exc)
                run_row.finished_at = datetime.now(UTC)
                await session.commit()
                await session.refresh(run_row)
                return run_row, 0, 0

        collected: list[NormalizedNote] = []
        search_errors: list[str] = []

        for kw in keywords:
            try:
                found = await connector.search_notes(kw, max_notes, cred_ctx)
                for note in found:
                    if not note.matched_keyword:
                        note.matched_keyword = kw
                    collected.append(note)
            except Exception as exc:
                search_errors.append(f"keyword={kw!r}: {exc}")

        if not collected and search_errors:
            async with _db_write_lock:
                run_row = await session.get(CrawlRun, run_id)
                assert run_row is not None
                run_row.status = "failed"
                run_row.error_message = "; ".join(search_errors)[:1000]
                run_row.finished_at = datetime.now(UTC)
                await session.commit()
                await session.refresh(run_row)
                return run_row, 0, 0

        # Cap distinct platform_note_ids to max_notes while keeping ALL keyword matches
        kept_ids: set[str] = set()
        kept_occurrences: list[NormalizedNote] = []
        first_by_id: dict[str, NormalizedNote] = {}
        for note in collected:
            nid = note.platform_note_id
            if nid not in kept_ids:
                if len(kept_ids) >= max_notes:
                    continue
                kept_ids.add(nid)
                first_by_id[nid] = note
            kept_occurrences.append(note)

        # Attempt detail enrichment once per unique note missing body content
        skipped_detail = 0
        detail_errors: list[str] = []
        for nid, rep_note in first_by_id.items():
            if not (rep_note.content or "").strip():
                try:
                    detail = await connector.fetch_note_detail(
                        nid,
                        cred_ctx,
                        xsec_token=rep_note.xsec_token,
                    )
                    if detail is not None:
                        if detail.content:
                            rep_note.content = detail.content
                        if detail.title and not rep_note.title:
                            rep_note.title = detail.title
                        if detail.tags:
                            rep_note.tags = detail.tags
                        if detail.published_at and rep_note.published_at is None:
                            rep_note.published_at = detail.published_at
                        rep_note.likes = max(rep_note.likes, detail.likes)
                        rep_note.collects = max(rep_note.collects, detail.collects)
                        rep_note.comments = max(rep_note.comments, detail.comments)
                        rep_note.shares = max(rep_note.shares, detail.shares)
                except Exception as exc:
                    skipped_detail += 1
                    detail_errors.append(f"{nid}: {exc}")

        # Phase 3: Persist deduplicated notes, snapshots, and final CrawlRun status under write lock.
        async with _db_write_lock:
            topic_row = await session.get(Topic, topic_id)
            run_row = await session.get(CrawlRun, run_id)
            assert topic_row is not None and run_row is not None

            finished_at = datetime.now(UTC)
            notes_new, notes_updated = await upsert_notes_for_topic(
                session,
                topic=topic_row,
                crawl_run=run_row,
                normalized_notes=kept_occurrences,
                captured_at=finished_at,
            )

            warnings: list[str] = []
            if search_errors:
                warnings.extend(search_errors)
            if skipped_detail > 0:
                warnings.append(
                    f"Skipped detail enrichment for {skipped_detail} notes ({detail_errors[0][:160]})"
                )

            run_row.notes_fetched = len(kept_ids)
            run_row.notes_new = notes_new
            run_row.notes_updated = notes_updated
            run_row.status = "partial" if warnings else "success"
            run_row.error_message = "; ".join(warnings)[:1000] if warnings else None
            run_row.finished_at = finished_at

            topic_row.last_run_at = finished_at

            await session.commit()
            await session.refresh(run_row)
            return run_row, notes_new, notes_updated
