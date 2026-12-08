"""Proactive system alerts: deduplicated notification dispatch and active alert detection."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    AppSetting,
    NotificationChannel,
    PlatformCredential,
    Report,
    ScheduleJob,
)
from app.notifications.base import NotificationPayload
from app.notifications.registry import notification_registry
from app.services.risk_control import get_cooldown_status
from app.services.trends import ensure_utc

logger = logging.getLogger(__name__)

ALERT_STATE_KEY = "system_alert_state"


def _parse_iso_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return ensure_utc(value)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return ensure_utc(parsed)
    except ValueError:
        return None


async def send_system_alert(
    session: AsyncSession,
    *,
    alert_key: str,
    title: str,
    message: str,
    severity: Literal["error", "warning"] = "error",
    cooldown_minutes: int = 60,
    now: datetime | None = None,
) -> bool:
    """Send a deduplicated system alert across all enabled notification channels."""
    ref = ensure_utc(now) or datetime.now(UTC)

    state_row = await session.get(AppSetting, ALERT_STATE_KEY)
    state: dict[str, str] = (
        dict(state_row.value_json)
        if state_row is not None and isinstance(state_row.value_json, dict)
        else {}
    )

    last_sent_at = _parse_iso_dt(state.get(alert_key))
    if last_sent_at is not None and (ref - last_sent_at) < timedelta(minutes=max(cooldown_minutes, 1)):
        return False

    channels = list(
        (
            await session.execute(
                select(NotificationChannel).where(NotificationChannel.enabled.is_(True))
            )
        )
        .scalars()
        .all()
    )
    if not channels:
        return False

    severity_tag = "严重" if severity == "error" else "警告"
    payload = NotificationPayload(
        report_id=0,
        title=f"[XHS Radar 告警 · {severity_tag}] {title}",
        summary_markdown=f"## {title}\n\n{message}",
        structured_json={
            "executive_summary": message,
            "key_insights": [message],
            "user_interest_highlights": [],
            "overall_sentiment": "negative",
            "recommended_actions": ["请登录 XHS Radar 管理台检查详细状态。"],
        },
        note_links=[],
        created_at=ref,
    )

    sent_any = False
    for ch in channels:
        config = dict(ch.config_json or {})
        if ch.webhook_format and "webhook_format" not in config:
            config["webhook_format"] = ch.webhook_format
        try:
            adapter = notification_registry.get(ch.channel_type)
            await adapter.send(payload, config, dry_run=False)
            sent_any = True
        except Exception as exc:
            logger.warning("Failed to deliver system alert '%s' via channel %s: %s", alert_key, ch.id, exc)

    if not sent_any:
        return False

    state[alert_key] = ref.isoformat()
    if state_row is None:
        state_row = AppSetting(key=ALERT_STATE_KEY, value_json=state, updated_at=ref)
        session.add(state_row)
    else:
        state_row.value_json = state
        state_row.updated_at = ref
    await session.commit()
    return True


async def get_active_system_alerts(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Inspect live DB state for active operational alerts."""
    ref = ensure_utc(now) or datetime.now(UTC)
    alerts: list[dict[str, Any]] = []

    # 1. Expired active credentials
    expired_creds = list(
        (
            await session.execute(
                select(PlatformCredential)
                .where(
                    PlatformCredential.is_active.is_(True),
                    PlatformCredential.status == "expired",
                )
                .order_by(PlatformCredential.id.desc())
            )
        )
        .scalars()
        .all()
    )
    for cred in expired_creds:
        alerts.append(
            {
                "id": f"credential_expired_{cred.id}",
                "severity": "error",
                "category": "credential_expired",
                "title": f"平台凭证已失效：{cred.name}",
                "message": cred.last_error or "小红书登录会话已过期，请重新扫码或更新 Cookie。",
                "action_path": "/settings?tab=credentials",
                "occurred_at": ensure_utc(cred.last_verified_at) or ensure_utc(cred.updated_at) or ref,
            }
        )

    # 2. Active risk-control cooldown
    cooldown = await get_cooldown_status(session, now=ref)
    if cooldown["cooldown_active"]:
        mins = max((int(cooldown["cooldown_remaining_seconds"]) + 59) // 60, 1)
        alerts.append(
            {
                "id": "risk_cooldown_active",
                "severity": "warning",
                "category": "risk_cooldown",
                "title": f"风控冷却保护生效中（约剩余 {mins} 分钟）",
                "message": cooldown.get("last_trigger_reason") or "近期采集触发小红书限流保护，已自动暂停新抓取。",
                "action_path": "/settings?tab=risk",
                "occurred_at": cooldown.get("last_trigger_at") or ref,
            }
        )

    # 3. Failed enabled schedule jobs
    failed_jobs = list(
        (
            await session.execute(
                select(ScheduleJob)
                .where(
                    ScheduleJob.enabled.is_(True),
                    ScheduleJob.last_status == "failed",
                )
                .order_by(ScheduleJob.id.asc())
            )
        )
        .scalars()
        .all()
    )
    for job in failed_jobs:
        alerts.append(
            {
                "id": f"schedule_failed_{job.id}",
                "severity": "error",
                "category": "schedule_failed",
                "title": f"定时任务执行失败：{job.name}",
                "message": job.last_error or "最近一次定时任务执行异常，请检查运行日志或重试。",
                "action_path": "/schedules",
                "occurred_at": ensure_utc(job.last_run_at) or ensure_utc(job.updated_at) or ref,
            }
        )

    # 4. Recent failed report dispatch (last 24h, latest 1)
    recent_cutoff = ref - timedelta(hours=24)
    failed_report = (
        await session.execute(
            select(Report)
            .where(
                Report.created_at >= recent_cutoff,
                Report.dispatch_status.in_(["failed", "partial_failed"]),
            )
            .order_by(Report.created_at.desc(), Report.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if failed_report is not None:
        alerts.append(
            {
                "id": f"dispatch_failed_{failed_report.id}",
                "severity": "warning",
                "category": "dispatch_failed",
                "title": f"报告推送失败：{failed_report.title}",
                "message": "最近 24 小时内有报告未成功推送到全部渠道，请检查邮件/Webhook 配置。",
                "action_path": "/reports",
                "occurred_at": ensure_utc(failed_report.created_at) or ref,
            }
        )

    return alerts
