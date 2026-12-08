"""Topic crawl execution service with anti-risk-control pacing, fair merge, and circuit breaker."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import random
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.connectors.base import (
    ConnectorAuthError,
    ConnectorRateLimitError,
    CredentialContext,
    NormalizedNote,
)
from app.connectors.registry import ConnectorRegistry
from app.models.entities import CrawlRun, Note, PlatformCredential, Topic
from app.services.blocklist import get_blocklist_settings, is_note_blocked
from app.services.dedup import upsert_notes_for_topic
from app.services.media_storage import download_note_images, existing_valid_local_images
from app.services.risk_control import (
    activate_cooldown,
    get_cooldown_status,
    get_risk_control_settings,
)
from app.services.trends import compute_heat_score, ensure_utc

logger = logging.getLogger(__name__)

_topic_locks: dict[int, asyncio.Lock] = {}
_db_write_lock = asyncio.Lock()
_live_api_crawl_lock = asyncio.Lock()
_last_live_crawl_finished_at: float | None = None
_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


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


def reset_crawler_runtime_state() -> None:
    """Reset module-level crawl pacing timestamps (intended for test isolation)."""
    global _last_live_crawl_finished_at
    _last_live_crawl_finished_at = None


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


async def _update_active_credential_status(
    session: AsyncSession,
    platform: str,
    *,
    status: str,
    error_message: str | None = None,
) -> None:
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
        return
    cred.status = status
    cred.last_error = str(error_message)[:1000] if error_message else None
    cred.last_verified_at = datetime.now(UTC)
    await session.commit()


async def _search_with_optional_sort(
    connector: Any,
    keyword: str,
    limit: int,
    credential: CredentialContext,
    *,
    sort: str,
) -> list[NormalizedNote]:
    try:
        sig = inspect.signature(connector.search_notes)
        accepts_sort = "sort" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
    except (TypeError, ValueError):
        accepts_sort = False

    if accepts_sort:
        return await connector.search_notes(keyword, limit, credential, sort=sort)
    return await connector.search_notes(keyword, limit, credential)


def _round_robin_merge(
    per_keyword_notes: list[list[NormalizedNote]],
    max_notes: int,
) -> tuple[set[str], list[NormalizedNote], dict[str, NormalizedNote]]:
    """Interleave notes fairly across keywords so keyword #1 does not starve keywords #2..N."""
    kept_ids: set[str] = set()
    kept_occurrences: list[NormalizedNote] = []
    first_by_id: dict[str, NormalizedNote] = {}

    if not per_keyword_notes:
        return kept_ids, kept_occurrences, first_by_id

    max_len = max((len(lst) for lst in per_keyword_notes), default=0)
    for idx in range(max_len):
        for kw_list in per_keyword_notes:
            if idx >= len(kw_list):
                continue
            note = kw_list[idx]
            nid = note.platform_note_id
            if nid not in kept_ids:
                if len(kept_ids) >= max_notes:
                    continue
                kept_ids.add(nid)
                first_by_id[nid] = note
            kept_occurrences.append(note)

    return kept_ids, kept_occurrences, first_by_id


async def _load_existing_complete_note_ids(
    session: AsyncSession,
    platform: str,
    platform_note_ids: set[str],
    *,
    require_published_at: bool,
) -> set[str]:
    if not platform_note_ids:
        return set()
    stmt = select(Note.platform_note_id, Note.content, Note.published_at).where(
        Note.platform == platform,
        Note.platform_note_id.in_(list(platform_note_ids)),
    )
    rows = (await session.execute(stmt)).all()
    complete_ids: set[str] = set()
    for pid, content, pub_at in rows:
        has_content = bool((content or "").strip())
        has_pub = True if not require_published_at else (pub_at is not None)
        if has_content and has_pub:
            complete_ids.add(str(pid))
    return complete_ids


async def _load_existing_note_media_map(
    session: AsyncSession,
    platform: str,
    platform_note_ids: set[str],
) -> dict[str, tuple[list[str], list[dict[str, Any]]]]:
    if not platform_note_ids:
        return {}
    stmt = select(
        Note.platform_note_id,
        Note.image_urls_json,
        Note.local_images_json,
    ).where(
        Note.platform == platform,
        Note.platform_note_id.in_(list(platform_note_ids)),
    )
    rows = (await session.execute(stmt)).all()
    return {
        str(pid): (list(img_urls or []), list(local_imgs or []))
        for pid, img_urls, local_imgs in rows
    }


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
    settings = get_settings()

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
            topic_search_sort = topic.search_sort or "general"
            max_note_age_days = topic.max_note_age_days
            keywords = [kw for kw in (topic.keywords_json or []) if str(kw).strip()]
            max_notes = max(int(max_notes_override or topic.max_notes_per_run or 20), 1)
            cred_ctx = await build_credential_context(session, topic_platform)
            risk_cfg = await get_risk_control_settings(session)
            blocklist_cfg = await get_blocklist_settings(session)

            # Check global cooldown circuit-breaker for live_api crawls
            if topic_mode == "live_api" and risk_cfg["enabled"]:
                cooldown = await get_cooldown_status(session, now=started_at)
                if cooldown["cooldown_active"]:
                    until_local = cooldown["cooldown_until"].astimezone(_SHANGHAI_TZ).strftime(
                        "%Y-%m-%d %H:%M"
                    )
                    reason = cooldown["last_trigger_reason"] or "风控限流"
                    run = CrawlRun(
                        topic_id=topic.id,
                        platform=topic_platform,
                        trigger_type=trigger_type,
                        status="failed",
                        error_message=(
                            f"处于风控冷却保护期（预计 {until_local} 恢复）：{reason}"
                        )[:1000],
                        started_at=started_at,
                        finished_at=started_at,
                    )
                    session.add(run)
                    await session.commit()
                    await session.refresh(run)
                    return run, 0, 0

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

        pacing_active = (
            topic_mode == "live_api"
            and bool(risk_cfg["enabled"])
            and bool(settings.CRAWL_ENABLE_PACING)
        )

        async def _execute_crawl_io() -> tuple[
            set[str],
            list[NormalizedNote],
            list[str],
            int,
            list[str],
            int,
            int,
            int,
        ]:
            global _last_live_crawl_finished_at

            if pacing_active and _last_live_crawl_finished_at is not None:
                inter_sec = float(risk_cfg["inter_topic_cooldown_sec"])
                if inter_sec > 0:
                    target_gap = inter_sec * random.uniform(0.85, 1.15)
                    elapsed = time.monotonic() - _last_live_crawl_finished_at
                    if elapsed < target_gap:
                        await asyncio.sleep(target_gap - elapsed)

            per_keyword_lists: list[list[NormalizedNote]] = []
            search_errors: list[str] = []
            circuit_broken = False
            live_api_succeeded = False
            had_cred_error = False
            age_cutoff = (
                datetime.now(UTC) - timedelta(days=int(max_note_age_days))
                if max_note_age_days is not None and int(max_note_age_days) > 0
                else None
            )
            skipped_stale = 0
            skipped_blocked = 0
            per_kw_limit = min(max_notes, 20) if topic_mode == "live_api" else max_notes

            try:
                for kw_idx, kw in enumerate(keywords):
                    if kw_idx > 0 and pacing_active:
                        d_min = float(risk_cfg["keyword_delay_min_sec"])
                        d_max = float(risk_cfg["keyword_delay_max_sec"])
                        if d_max > 0:
                            await asyncio.sleep(random.uniform(d_min, d_max))

                    try:
                        found = await _search_with_optional_sort(
                            connector,
                            kw,
                            per_kw_limit,
                            cred_ctx,
                            sort=topic_search_sort,
                        )
                        if topic_mode == "live_api":
                            live_api_succeeded = True
                        kw_filtered: list[NormalizedNote] = []
                        for note in found:
                            if not note.matched_keyword:
                                note.matched_keyword = kw
                            if blocklist_cfg.get("enabled") and is_note_blocked(note, blocklist_cfg):
                                skipped_blocked += 1
                                continue
                            if age_cutoff is not None and note.published_at is not None:
                                pub_utc = ensure_utc(note.published_at)
                                if pub_utc is not None and pub_utc < age_cutoff:
                                    skipped_stale += 1
                                    continue
                            kw_filtered.append(note)
                        if kw_filtered:
                            per_keyword_lists.append(kw_filtered)
                    except ConnectorAuthError as exc:
                        async with _db_write_lock:
                            await _update_active_credential_status(
                                session,
                                topic_platform,
                                status="expired",
                                error_message=str(exc),
                            )
                            with contextlib.suppress(Exception):
                                from app.services.alerts import send_system_alert

                                await send_system_alert(
                                    session,
                                    alert_key=f"cred_expired:{topic_platform}",
                                    title="小红书凭证已失效",
                                    message=f"主题 #{topic_id} 采集时检测到凭证失效：{exc}",
                                    severity="error",
                                    cooldown_minutes=60,
                                )
                        search_errors.append(f"keyword={kw!r}: {exc}")
                        had_cred_error = True
                        circuit_broken = True
                        break
                    except ConnectorRateLimitError as exc:
                        async with _db_write_lock:
                            await _update_active_credential_status(
                                session,
                                topic_platform,
                                status="rate_limited",
                                error_message=str(exc),
                            )
                            if risk_cfg["enabled"]:
                                await activate_cooldown(
                                    session,
                                    int(risk_cfg["rate_limit_cooldown_minutes"]),
                                    str(exc),
                                )
                            with contextlib.suppress(Exception):
                                from app.services.alerts import send_system_alert

                                await send_system_alert(
                                    session,
                                    alert_key=f"rate_limit:{topic_platform}",
                                    title="小红书触发风控限流",
                                    message=f"主题 #{topic_id} 触发风控限流：{exc}",
                                    severity="warning",
                                    cooldown_minutes=120,
                                )
                        search_errors.append(f"keyword={kw!r}: {exc}")
                        had_cred_error = True
                        circuit_broken = True
                        break
                    except Exception as exc:
                        search_errors.append(f"keyword={kw!r}: {exc}")

                kept_ids, kept_occurrences, first_by_id = _round_robin_merge(
                    per_keyword_lists, max_notes
                )

                skipped_detail = 0
                detail_errors: list[str] = []
                capped_detail = 0
                detail_budget = 0

                if kept_ids and not circuit_broken:
                    existing_complete_ids: set[str] = set()
                    existing_media_map: dict[str, tuple[list[str], list[dict[str, Any]]]] = {}
                    async with _db_write_lock:
                        if risk_cfg["skip_existing_detail_fetch"]:
                            existing_complete_ids = await _load_existing_complete_note_ids(
                                session,
                                topic_platform,
                                kept_ids,
                                require_published_at=(age_cutoff is not None),
                            )
                        if settings.DOWNLOAD_NOTE_IMAGES:
                            existing_media_map = await _load_existing_note_media_map(
                                session, topic_platform, kept_ids
                            )

                    detail_budget = (
                        int(risk_cfg["max_detail_fetches_per_run"])
                        if (topic_mode == "live_api" and risk_cfg["enabled"])
                        else len(first_by_id)
                    )
                    detail_fetches_done = 0
                    post_detail_stale_ids: set[str] = set()

                    # Prioritize highest-heat notes so limited detail budget goes to top notes first
                    prioritized_items = sorted(
                        first_by_id.items(),
                        key=lambda kv: compute_heat_score(
                            likes=kv[1].likes,
                            collects=kv[1].collects,
                            comments=kv[1].comments,
                            shares=kv[1].shares,
                            published_at=kv[1].published_at,
                        ),
                        reverse=True,
                    )

                    for nid, rep_note in prioritized_items:
                        needs_detail = not (rep_note.content or "").strip() or (
                            age_cutoff is not None and rep_note.published_at is None
                        )
                        if not needs_detail:
                            continue
                        if risk_cfg["skip_existing_detail_fetch"] and nid in existing_complete_ids:
                            continue
                        if detail_fetches_done >= detail_budget:
                            capped_detail += 1
                            continue

                        if pacing_active:
                            d_min = float(risk_cfg["detail_delay_min_sec"])
                            d_max = float(risk_cfg["detail_delay_max_sec"])
                            if d_max > 0:
                                await asyncio.sleep(random.uniform(d_min, d_max))

                        try:
                            detail = await connector.fetch_note_detail(
                                nid,
                                cred_ctx,
                                xsec_token=rep_note.xsec_token,
                            )
                            detail_fetches_done += 1
                            if detail is not None:
                                if detail.content:
                                    rep_note.content = detail.content
                                if detail.title and not rep_note.title:
                                    rep_note.title = detail.title
                                if detail.tags:
                                    rep_note.tags = detail.tags
                                if detail.published_at:
                                    rep_note.published_at = detail.published_at
                                    rep_note.published_at_is_exact = detail.published_at_is_exact
                                if detail.image_urls:
                                    rep_note.image_urls = detail.image_urls
                                if detail.cover_url:
                                    rep_note.cover_url = detail.cover_url
                                if detail.raw_payload:
                                    rep_note.raw_payload = detail.raw_payload
                                rep_note.likes = max(rep_note.likes, detail.likes)
                                rep_note.collects = max(rep_note.collects, detail.collects)
                                rep_note.comments = max(rep_note.comments, detail.comments)
                                rep_note.shares = max(rep_note.shares, detail.shares)

                                if age_cutoff is not None and rep_note.published_at is not None:
                                    pub_utc = ensure_utc(rep_note.published_at)
                                    if pub_utc is not None and pub_utc < age_cutoff:
                                        post_detail_stale_ids.add(nid)
                                        skipped_stale += 1
                        except ConnectorAuthError as exc:
                            async with _db_write_lock:
                                await _update_active_credential_status(
                                    session,
                                    topic_platform,
                                    status="expired",
                                    error_message=str(exc),
                                )
                                with contextlib.suppress(Exception):
                                    from app.services.alerts import send_system_alert

                                    await send_system_alert(
                                        session,
                                        alert_key=f"cred_expired:{topic_platform}",
                                        title="小红书凭证已失效",
                                        message=f"主题 #{topic_id} 拉取详情时凭证失效：{exc}",
                                        severity="error",
                                        cooldown_minutes=60,
                                    )
                            skipped_detail += 1
                            detail_errors.append(f"{nid}: {exc}")
                            had_cred_error = True
                            break
                        except ConnectorRateLimitError as exc:
                            async with _db_write_lock:
                                await _update_active_credential_status(
                                    session,
                                    topic_platform,
                                    status="rate_limited",
                                    error_message=str(exc),
                                )
                                if risk_cfg["enabled"]:
                                    await activate_cooldown(
                                        session,
                                        int(risk_cfg["rate_limit_cooldown_minutes"]),
                                        str(exc),
                                    )
                                with contextlib.suppress(Exception):
                                    from app.services.alerts import send_system_alert

                                    await send_system_alert(
                                        session,
                                        alert_key=f"rate_limit:{topic_platform}",
                                        title="小红书触发风控限流",
                                        message=f"主题 #{topic_id} 拉取详情时触发风控限流：{exc}",
                                        severity="warning",
                                        cooldown_minutes=120,
                                    )
                            skipped_detail += 1
                            detail_errors.append(f"{nid}: {exc}")
                            had_cred_error = True
                            break
                        except Exception as exc:
                            skipped_detail += 1
                            detail_errors.append(f"{nid}: {exc}")

                    if post_detail_stale_ids:
                        kept_ids = kept_ids - post_detail_stale_ids
                        kept_occurrences = [
                            n for n in kept_occurrences if n.platform_note_id not in post_detail_stale_ids
                        ]

                    if settings.DOWNLOAD_NOTE_IMAGES:
                        for nid, rep_note in prioritized_items:
                            if nid not in kept_ids:
                                continue
                            existing_urls, existing_local = existing_media_map.get(nid, ([], []))
                            target_urls = rep_note.image_urls or existing_urls
                            if not target_urls:
                                valid_local = existing_valid_local_images(existing_local)
                                if valid_local:
                                    rep_note.local_images = valid_local
                                continue
                            rep_note.local_images = await download_note_images(
                                topic_platform,
                                nid,
                                target_urls,
                                existing_local_images=existing_local,
                                pacing=pacing_active,
                            )

                return (
                    kept_ids,
                    kept_occurrences,
                    search_errors,
                    skipped_detail,
                    detail_errors,
                    capped_detail,
                    detail_budget,
                    skipped_stale,
                    circuit_broken,
                    live_api_succeeded,
                    had_cred_error,
                )
            finally:
                if topic_mode == "live_api":
                    _last_live_crawl_finished_at = time.monotonic()

        if topic_mode == "live_api":
            async with _live_api_crawl_lock:
                (
                    kept_ids,
                    kept_occurrences,
                    search_errors,
                    skipped_detail,
                    detail_errors,
                    capped_detail,
                    detail_budget,
                    skipped_stale,
                    circuit_broken,
                    live_api_succeeded,
                    had_cred_error,
                ) = await _execute_crawl_io()
        else:
            (
                kept_ids,
                kept_occurrences,
                search_errors,
                skipped_detail,
                detail_errors,
                capped_detail,
                detail_budget,
                skipped_stale,
                circuit_broken,
                live_api_succeeded,
                had_cred_error,
            ) = await _execute_crawl_io()

        if not kept_occurrences and search_errors:
            async with _db_write_lock:
                run_row = await session.get(CrawlRun, run_id)
                assert run_row is not None
                run_row.status = "failed"
                run_row.error_message = "; ".join(search_errors)[:1000]
                run_row.finished_at = datetime.now(UTC)
                await session.commit()
                await session.refresh(run_row)
                return run_row, 0, 0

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
            if capped_detail > 0:
                logger.info(
                    "Topic %s capped detail enrichment for %s notes due to risk-control budget",
                    topic_id,
                    capped_detail,
                )
                warnings.append(
                    f"受风控单次详情上限（{detail_budget} 篇）限制，另有 {capped_detail} 篇笔记暂未拉取正文（可在笔记详情页手动补抓或调大风控预算）"
                )
            if skipped_stale > 0:
                logger.info(
                    "Topic %s filtered %s stale notes older than %s days",
                    topic_id,
                    skipped_stale,
                    max_note_age_days,
                )

            run_row.notes_fetched = len(kept_ids)
            run_row.notes_new = notes_new
            run_row.notes_updated = notes_updated
            run_row.status = "partial" if warnings else "success"
            run_row.error_message = "; ".join(warnings)[:1000] if warnings else None
            run_row.finished_at = finished_at

            topic_row.last_run_at = finished_at

            if (
                topic_mode == "live_api"
                and live_api_succeeded
                and not circuit_broken
                and not had_cred_error
            ):
                active_cred_stmt = (
                    select(PlatformCredential)
                    .where(
                        PlatformCredential.platform == topic_platform,
                        PlatformCredential.is_active.is_(True),
                    )
                    .order_by(PlatformCredential.id.desc())
                    .limit(1)
                )
                active_cred = (await session.execute(active_cred_stmt)).scalar_one_or_none()
                if active_cred is not None and (
                    active_cred.status != "valid" or active_cred.last_error is not None
                ):
                    active_cred.status = "valid"
                    active_cred.last_error = None
                    active_cred.last_verified_at = finished_at

            await session.commit()
            await session.refresh(run_row)
            return run_row, notes_new, notes_updated


@contextlib.asynccontextmanager
async def _noop_cm():  # pragma: no cover - kept for readability if needed
    yield


async def refresh_single_note_by_id(
    session: AsyncSession,
    note_id: int,
    *,
    force_images: bool = False,
    registry: ConnectorRegistry | None = None,
) -> Note:
    """Manually re-fetch a single note's detail body, exact publish time, metrics, and local images."""
    from app.connectors import default_connector_registry
    from app.connectors.xiaohongshu import _extract_image_urls
    from app.services.dedup import _merge_ordered

    note = await session.get(Note, note_id)
    if note is None:
        raise LookupError(f"Note {note_id} not found")

    reg = registry or default_connector_registry
    try:
        connector = reg.get(note.platform, "live_api")
    except KeyError:
        try:
            connector = reg.get(note.platform, "fixture")
        except KeyError:
            connector = reg.get(note.platform, "rss_stub")

    cred_ctx = await build_credential_context(session, note.platform)
    settings = get_settings()

    detail = await connector.fetch_note_detail(
        note.platform_note_id,
        cred_ctx,
        xsec_token=note.xsec_token,
    )

    fallback_urls = list(note.image_urls_json or [])
    if not fallback_urls and isinstance(note.raw_payload_json, dict):
        raw_card = note.raw_payload_json.get("note_card")
        if isinstance(raw_card, dict):
            fallback_urls = _extract_image_urls(raw_card)

    target_image_urls = (detail.image_urls if detail and detail.image_urls else fallback_urls)
    downloaded_local: list[dict[str, Any]] | None = None
    if target_image_urls and (settings.DOWNLOAD_NOTE_IMAGES or force_images):
        downloaded_local = await download_note_images(
            note.platform,
            note.platform_note_id,
            target_image_urls,
            existing_local_images=note.local_images_json,
            force=force_images,
            pacing=False,
        )

    async with _db_write_lock:
        note_row = await session.get(Note, note_id)
        if note_row is None:
            raise LookupError(f"Note {note_id} not found")

        now = datetime.now(UTC)
        if detail is not None:
            if detail.title:
                note_row.title = detail.title
            if detail.content:
                note_row.content = detail.content
            if detail.tags:
                note_row.tags_json = _merge_ordered(note_row.tags_json, detail.tags)
            if detail.published_at and (note_row.published_at is None or detail.published_at_is_exact):
                note_row.published_at = detail.published_at
            if detail.cover_url:
                note_row.cover_url = detail.cover_url
            if detail.raw_payload:
                note_row.raw_payload_json = detail.raw_payload

            prev_heat = float(note_row.latest_heat_score or 0.0)
            note_row.latest_likes = max(note_row.latest_likes, detail.likes)
            note_row.latest_collects = max(note_row.latest_collects, detail.collects)
            note_row.latest_comments = max(note_row.latest_comments, detail.comments)
            note_row.latest_shares = max(note_row.latest_shares, detail.shares)
            new_heat = compute_heat_score(
                likes=note_row.latest_likes,
                collects=note_row.latest_collects,
                comments=note_row.latest_comments,
                shares=note_row.latest_shares,
                published_at=note_row.published_at,
                reference_time=now,
            )
            note_row.latest_heat_score = new_heat
            note_row.heat_delta = round(new_heat - prev_heat, 2)

        if target_image_urls:
            note_row.image_urls_json = list(dict.fromkeys(target_image_urls))
        if downloaded_local is not None:
            note_row.local_images_json = downloaded_local
        note_row.last_seen_at = now
        await session.commit()
        await session.refresh(note_row)
        return note_row
