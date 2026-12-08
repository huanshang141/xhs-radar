"""Periodic report generation, candidate deduplication, and notification dispatch."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.connectors.base import ConnectorAuthError, ConnectorRateLimitError
from app.llm.registry import llm_registry
from app.llm.summarizer import TopicSummarizer
from app.models.entities import (
    LLMProvider,
    Note,
    NotificationChannel,
    Report,
    ReportItem,
    Topic,
    TopicNote,
)
from app.models.schemas import ReportItemOut, ReportOut, redact_sensitive_text
from app.notifications.base import NotificationPayload
from app.notifications.html_renderer import to_beijing_dt
from app.notifications.registry import notification_registry
from app.services.blocklist import get_blocklist_settings, is_note_blocked
from app.services.crawler import build_credential_context
from app.services.prompts import get_app_locale, get_prompt_settings
from app.services.risk_control import get_cooldown_status
from app.services.trends import ensure_utc

logger = logging.getLogger(__name__)


class NoCandidateNotesError(ValueError):
    """Raised when no candidate notes match the report window/deduplication criteria."""


async def select_report_candidates(
    session: AsyncSession,
    *,
    topic_id: int | None = None,
    days: int = 7,
    include_already_reported: bool = False,
    max_note_age_days: int | None = None,
    sort_by: Literal["heat", "recent"] = "heat",
) -> list[Note]:
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=max(days, 1))

    if topic_id is not None:
        stmt = (
            select(Note)
            .join(TopicNote, TopicNote.note_id == Note.id)
            .where(
                TopicNote.topic_id == topic_id,
                Note.last_seen_at >= cutoff,
            )
        )
        if not include_already_reported:
            stmt = stmt.where(TopicNote.last_reported_at.is_(None))
    else:
        stmt = select(Note).where(Note.last_seen_at >= cutoff)
        if not include_already_reported:
            stmt = stmt.where(Note.last_reported_at.is_(None))

    if max_note_age_days is not None and int(max_note_age_days) > 0:
        age_cutoff = now - timedelta(days=int(max_note_age_days))
        stmt = stmt.where(or_(Note.published_at.is_(None), Note.published_at >= age_cutoff))

    if sort_by == "recent":
        stmt = stmt.order_by(
            func.coalesce(Note.published_at, Note.first_seen_at).desc(),
            Note.latest_heat_score.desc(),
        )
    else:
        stmt = stmt.order_by(Note.latest_heat_score.desc(), Note.last_seen_at.desc())
    rows = list((await session.execute(stmt)).scalars().all())
    blocklist_cfg = await get_blocklist_settings(session)
    if blocklist_cfg.get("enabled"):
        rows = [n for n in rows if not is_note_blocked(n, blocklist_cfg)]
    return rows


async def dispatch_report(
    session: AsyncSession,
    report: Report,
    *,
    channel_ids: list[int] | None = None,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    stmt = select(NotificationChannel)
    if channel_ids is not None:
        if not channel_ids:
            return []
        stmt = stmt.where(NotificationChannel.id.in_(channel_ids))
    else:
        stmt = stmt.where(NotificationChannel.enabled.is_(True))

    channels = list((await session.execute(stmt)).scalars().all())
    if not channels:
        return []

    # Only surface LLM-recommended highlight links in push notifications (avoid dumping full candidate list)
    structured = dict(report.structured_json or {})
    raw_highlights = structured.get("user_interest_highlights")
    note_links: list[dict[str, str]] = []
    if isinstance(raw_highlights, list):
        for item in raw_highlights:
            if not isinstance(item, dict):
                continue
            url = str(item.get("note_url") or "").strip()
            if not url:
                continue
            title = str(item.get("title") or item.get("note_id") or url).strip()
            note_links.append({"title": title, "url": url})

    payload = NotificationPayload(
        report_id=report.id,
        title=report.title,
        summary_markdown=report.summary_markdown,
        structured_json=structured,
        note_links=note_links,
        created_at=ensure_utc(report.created_at) or datetime.now(UTC),
    )

    results: list[dict[str, Any]] = []
    success_count = 0
    fail_count = 0
    now = datetime.now(UTC)
    now_local_iso = to_beijing_dt(now).isoformat()

    for ch in channels:
        config = dict(ch.config_json or {})
        if ch.webhook_format and "webhook_format" not in config:
            config["webhook_format"] = ch.webhook_format
        try:
            adapter = notification_registry.get(ch.channel_type)
            send_res = await adapter.send(payload, config, dry_run=dry_run)
            entry = {
                "channel_id": ch.id,
                "channel_name": ch.name,
                "channel_type": ch.channel_type,
                "ok": True,
                "dry_run": dry_run,
                "timestamp": now_local_iso,
                "detail": send_res,
            }
            if not dry_run:
                ch.last_sent_at = now
                ch.last_error = None
            success_count += 1
        except Exception as exc:
            safe_err = redact_sensitive_text(str(exc))
            entry = {
                "channel_id": ch.id,
                "channel_name": ch.name,
                "channel_type": ch.channel_type,
                "ok": False,
                "dry_run": dry_run,
                "timestamp": now_local_iso,
                "error": safe_err,
            }
            if not dry_run:
                ch.last_error = safe_err
            fail_count += 1
        results.append(entry)

    existing_log = list(report.dispatch_log_json or [])
    report.dispatch_log_json = existing_log + results
    if not dry_run:
        if fail_count == 0 and success_count > 0:
            report.dispatch_status = "dispatched"
        elif success_count > 0 and fail_count > 0:
            report.dispatch_status = "partial_failed"
        elif fail_count > 0:
            report.dispatch_status = "failed"

    await session.flush()
    return results


async def generate_report(
    session: AsyncSession,
    *,
    topic_id: int | None = None,
    days: int = 7,
    include_already_reported: bool = False,
    channel_ids: list[int] | None = None,
    dispatch_all_enabled: bool = False,
    dry_run: bool = False,
    allow_extractive_fallback: bool = False,
    custom_prompt_override: str | None = None,
    include_images: bool = True,
    include_comments: bool = False,
    progress_cb: Callable[[str, int, str], Awaitable[None]] | None = None,
) -> Report:
    async def _emit(stage: str, pct: int, msg: str) -> None:
        if progress_cb is not None:
            await progress_cb(stage, pct, msg)

    locale = await get_app_locale(session)
    prompt_cfg = await get_prompt_settings(session)

    topic: Topic | None = None
    topic_name = "全主题综合简报" if locale != "en-US" else "Cross-Topic Digest"
    if topic_id is not None:
        topic = await session.get(Topic, topic_id)
        if topic is None:
            raise LookupError(f"Topic {topic_id} not found")
        topic_name = topic.name

    await _emit("loading_notes", 15, "正在筛选候选笔记与计算热度排序...")
    sort_by: Literal["heat", "recent"] = (
        "recent" if (topic is not None and topic.report_sort_by == "recent") else "heat"
    )
    candidates = await select_report_candidates(
        session,
        topic_id=topic_id,
        days=days,
        include_already_reported=include_already_reported,
        max_note_age_days=topic.max_note_age_days if topic else None,
        sort_by=sort_by,
    )
    if not candidates:
        raise NoCandidateNotesError(
            f"No candidate notes found for '{topic_name}' in the last {days} days"
        )

    now = datetime.now(UTC)
    period_start = now - timedelta(days=max(days, 1))
    period_end = now

    comments_enriched_notes = 0
    if include_comments:
        settings = get_settings()
        cooldown = await get_cooldown_status(session, now=now)
        if not cooldown.get("cooldown_active"):
            from app.connectors import default_connector_registry

            max_comment_notes = max(int(settings.REPORT_MAX_COMMENT_NOTES), 1)
            max_comments_per_note = max(int(settings.REPORT_MAX_COMMENTS_PER_NOTE), 1)
            targets = [n for n in candidates if not (n.top_comments_json or [])][:max_comment_notes]
            if targets:
                try:
                    connector = default_connector_registry.get("xiaohongshu", "live_api")
                    cred_ctx = await build_credential_context(session, "xiaohongshu")
                    for c_idx, note in enumerate(targets):
                        if c_idx > 0:
                            await asyncio.sleep(random.uniform(1.5, 3.0))
                        try:
                            fetched_comments = await connector.fetch_note_comments(
                                note.platform_note_id,
                                cred_ctx,
                                xsec_token=note.xsec_token,
                                limit=max_comments_per_note,
                            )
                            if fetched_comments:
                                note.top_comments_json = fetched_comments
                                comments_enriched_notes += 1
                        except (ConnectorAuthError, ConnectorRateLimitError) as exc:
                            logger.warning(
                                "Stopping report comment enrichment due to auth/rate-limit: %s",
                                exc,
                            )
                            break
                        except Exception as exc:
                            logger.warning(
                                "Failed to enrich comments for note %s: %s",
                                note.platform_note_id,
                                exc,
                            )
                except Exception as exc:
                    logger.warning("Skipped report comment enrichment: %s", exc)

    # Resolve active LLM provider
    llm_stmt = (
        select(LLMProvider)
        .where(LLMProvider.is_active.is_(True))
        .order_by(LLMProvider.id.desc())
        .limit(1)
    )
    provider = (await session.execute(llm_stmt)).scalar_one_or_none()
    adapter = None
    provider_name = None
    model_name = None
    if provider is not None:
        provider_name = provider.name
        model_name = provider.model
        adapter = llm_registry.create(
            provider.provider_type,
            base_url=provider.base_url,
            api_key=provider.api_key,
            model=provider.model,
            temperature=provider.temperature,
            max_tokens=provider.max_tokens,
            timeout=provider.timeout_seconds,
        )

    await _emit(
        "calling_llm",
        45,
        f"正在调用模型生成情报摘要（共 {len(candidates)} 篇候选笔记）...",
    )
    summarizer = TopicSummarizer()
    try:
        summary_output, summary_markdown = await summarizer.summarize(
            topic_name,
            candidates,
            adapter,
            allow_extractive_fallback=allow_extractive_fallback,
            system_prompt=prompt_cfg["system_prompt"],
            user_prompt_template=prompt_cfg["user_prompt_template"],
            topic_custom_prompt=topic.custom_prompt if topic else None,
            custom_prompt_override=custom_prompt_override,
            keywords=topic.keywords_json if topic else None,
            period_days=days,
            locale=locale,
            include_images=include_images,
        )
    finally:
        if adapter is not None and hasattr(adapter, "aclose"):
            await adapter.aclose()  # type: ignore[attr-defined]

    highlight_reason_by_nid: dict[str, str] = {}
    for h in summary_output.user_interest_highlights:
        nid = str(h.get("note_id") or "").strip()
        if nid and h.get("why_relevant"):
            highlight_reason_by_nid[nid] = str(h["why_relevant"])

    prompt_ver_id = prompt_cfg.get("active_version_id")
    prompt_ver_num = prompt_cfg.get("active_version")
    prompt_ver_name = prompt_cfg.get("active_version_name")
    prompt_ver_label = (
        f"v{prompt_ver_num} · {prompt_ver_name}" if prompt_ver_num is not None else None
    )

    await _emit("saving_report", 80, "正在保存周期报告与更新笔记收录标记...")
    structured_payload = summary_output.model_dump()
    if summarizer.last_analysis_meta:
        meta_copy = dict(summarizer.last_analysis_meta)
        meta_copy["comments_enriched_notes"] = comments_enriched_notes
        structured_payload["analysis_meta"] = meta_copy
    now_local = to_beijing_dt(now)
    tz_label = "北京时间" if locale != "en-US" else "UTC+8"
    report = Report(
        topic_id=topic_id,
        title=f"{topic_name} · {now_local.strftime('%Y-%m-%d %H:%M')} ({tz_label})",
        period_start=period_start,
        period_end=period_end,
        llm_provider_name=provider_name or ("extractive_fallback" if allow_extractive_fallback else None),
        llm_model=model_name or ("deterministic" if allow_extractive_fallback else None),
        prompt_version_id=prompt_ver_id,
        prompt_version_label=prompt_ver_label,
        summary_markdown=summary_markdown,
        structured_json=structured_payload,
        note_count=len(candidates),
        dispatch_status="pending",
        dispatch_log_json=[],
        created_at=now,
    )
    session.add(report)
    await session.flush()

    candidate_ids: list[int] = []
    for rank, note in enumerate(candidates, start=1):
        candidate_ids.append(note.id)
        session.add(
            ReportItem(
                report_id=report.id,
                note_id=note.id,
                rank=rank,
                reason=highlight_reason_by_nid.get(note.platform_note_id),
            )
        )
        note.last_reported_at = now

    if topic_id is not None and candidate_ids:
        tn_stmt = select(TopicNote).where(
            TopicNote.topic_id == topic_id,
            TopicNote.note_id.in_(candidate_ids),
        )
        for tn in (await session.execute(tn_stmt)).scalars().all():
            tn.last_reported_at = now

    await session.flush()

    if dispatch_all_enabled:
        await _emit("dispatching", 92, "正在执行报告渠道推送...")
        await dispatch_report(session, report, channel_ids=None, dry_run=dry_run)
    elif channel_ids is not None and len(channel_ids) > 0:
        await _emit("dispatching", 92, "正在执行报告渠道推送...")
        await dispatch_report(session, report, channel_ids=channel_ids, dry_run=dry_run)

    await session.commit()
    await session.refresh(report)
    await _emit("completed", 100, "周期报告生成完成")
    return report


async def report_to_schema(
    session: AsyncSession,
    report: Report,
    *,
    include_items: bool = False,
) -> ReportOut:
    topic_name: str | None = None
    if report.topic_id is not None:
        topic = await session.get(Topic, report.topic_id)
        if topic is not None:
            topic_name = topic.name

    items_out: list[ReportItemOut] | None = None
    if include_items:
        rows = (
            await session.execute(
                select(ReportItem, Note)
                .join(Note, Note.id == ReportItem.note_id)
                .where(ReportItem.report_id == report.id)
                .order_by(ReportItem.rank.asc())
            )
        ).all()
        items_out = [
            ReportItemOut(
                note_id=note.id,
                title=note.title or note.platform_note_id,
                note_url=note.note_url,
                heat_score=note.latest_heat_score,
                rank=ri.rank,
                reason=ri.reason,
            )
            for ri, note in rows
        ]

    return ReportOut(
        id=report.id,
        topic_id=report.topic_id,
        topic_name=topic_name,
        title=report.title,
        period_start=ensure_utc(report.period_start) or datetime.now(UTC),
        period_end=ensure_utc(report.period_end) or datetime.now(UTC),
        llm_provider_name=report.llm_provider_name,
        llm_model=report.llm_model,
        prompt_version_id=report.prompt_version_id,
        prompt_version_label=report.prompt_version_label,
        summary_markdown=report.summary_markdown,
        structured_json=dict(report.structured_json or {}),
        note_count=report.note_count,
        dispatch_status=report.dispatch_status,
        dispatch_log=list(report.dispatch_log_json or []),
        items=items_out,
        created_at=ensure_utc(report.created_at) or datetime.now(UTC),
    )
