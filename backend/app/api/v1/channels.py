"""Notification channel CRUD and test-dispatch endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.entities import NotificationChannel
from app.models.schemas import (
    ChannelCreate,
    ChannelOut,
    ChannelTestRequest,
    ChannelTestResponse,
    ChannelUpdate,
    DeleteResponse,
    mask_channel_config,
    redact_sensitive_text,
)
from app.notifications.base import NotificationPayload
from app.notifications.html_renderer import format_beijing_time
from app.notifications.registry import notification_registry
from app.services.prompts import get_app_locale
from app.services.trends import ensure_utc

router = APIRouter(prefix="/channels", tags=["channels"])


def _channel_to_out(ch: NotificationChannel) -> ChannelOut:
    return ChannelOut(
        id=ch.id,
        name=ch.name,
        channel_type=ch.channel_type,
        webhook_format=ch.webhook_format,
        config_masked=mask_channel_config(ch.config_json),
        enabled=ch.enabled,
        last_sent_at=ensure_utc(ch.last_sent_at),
        last_error=ch.last_error,
        created_at=ensure_utc(ch.created_at) or datetime.now(UTC),
        updated_at=ensure_utc(ch.updated_at) or datetime.now(UTC),
    )


@router.get("", response_model=list[ChannelOut])
async def list_channels(session: AsyncSession = Depends(get_db)) -> list[ChannelOut]:
    rows = list(
        (
            await session.execute(
                select(NotificationChannel).order_by(NotificationChannel.id.desc())
            )
        )
        .scalars()
        .all()
    )
    return [_channel_to_out(c) for c in rows]


@router.post("", response_model=ChannelOut, status_code=status.HTTP_201_CREATED)
async def create_channel(
    payload: ChannelCreate,
    session: AsyncSession = Depends(get_db),
) -> ChannelOut:
    existing = (
        await session.execute(
            select(NotificationChannel).where(NotificationChannel.name == payload.name.strip())
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=409, detail=f"Channel '{payload.name}' already exists"
        )

    now = datetime.now(UTC)
    ch = NotificationChannel(
        name=payload.name.strip(),
        channel_type=payload.channel_type,
        webhook_format=payload.webhook_format,
        config_json=dict(payload.config_json or {}),
        enabled=payload.enabled,
        created_at=now,
        updated_at=now,
    )
    session.add(ch)
    await session.commit()
    await session.refresh(ch)
    return _channel_to_out(ch)


@router.patch("/{channel_id}", response_model=ChannelOut)
async def update_channel(
    channel_id: int,
    payload: ChannelUpdate,
    session: AsyncSession = Depends(get_db),
) -> ChannelOut:
    ch = await session.get(NotificationChannel, channel_id)
    if ch is None:
        raise HTTPException(status_code=404, detail=f"Channel {channel_id} not found")

    if payload.name is not None and payload.name.strip() != ch.name:
        dup = (
            await session.execute(
                select(NotificationChannel).where(
                    NotificationChannel.name == payload.name.strip()
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise HTTPException(status_code=409, detail=f"Channel '{payload.name}' already exists")
        ch.name = payload.name.strip()

    if payload.channel_type is not None:
        ch.channel_type = payload.channel_type
    if "webhook_format" in payload.model_fields_set:
        ch.webhook_format = payload.webhook_format
    if payload.config_json is not None:
        existing_cfg = dict(ch.config_json or {})
        merged_cfg = dict(payload.config_json)
        secret_keys = ("password", "secret", "token", "api_key", "webhook_secret", "pass")
        for sk in secret_keys:
            incoming_val = merged_cfg.get(sk)
            if sk in existing_cfg and (
                sk not in merged_cfg
                or incoming_val is None
                or (isinstance(incoming_val, str) and (not incoming_val.strip() or incoming_val.strip() == "***" or "****" in incoming_val))
            ):
                merged_cfg[sk] = existing_cfg[sk]

        if (
            "url" in merged_cfg
            and isinstance(merged_cfg["url"], str)
            and "****" in merged_cfg["url"]
            and isinstance(existing_cfg.get("url"), str)
        ):
            merged_cfg["url"] = existing_cfg["url"]

        if isinstance(merged_cfg.get("headers"), dict) and isinstance(existing_cfg.get("headers"), dict):
            for hk, hv in list(merged_cfg["headers"].items()):
                if isinstance(hv, str) and "****" in hv and hk in existing_cfg["headers"]:
                    merged_cfg["headers"][hk] = existing_cfg["headers"][hk]

        ch.config_json = merged_cfg
    if payload.enabled is not None:
        ch.enabled = payload.enabled

    ch.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(ch)
    return _channel_to_out(ch)


@router.post("/{channel_id}/test", response_model=ChannelTestResponse)
async def test_channel(
    channel_id: int,
    payload: ChannelTestRequest | None = None,
    session: AsyncSession = Depends(get_db),
) -> ChannelTestResponse:
    ch = await session.get(NotificationChannel, channel_id)
    if ch is None:
        raise HTTPException(status_code=404, detail=f"Channel {channel_id} not found")

    dry_run = payload.dry_run if payload is not None else True
    locale = await get_app_locale(session)
    now = datetime.now(UTC)
    if locale != "en-US":
        test_title = f"XHS Radar 测试通知 · {format_beijing_time(now, locale=locale)}"
        test_md = (
            "## 通知渠道连通性测试\n\n"
            "这是一条来自 **XHS Radar** 的测试消息，用于验证 HTML 邮件排版与北京时间展示。\n\n"
            "- **示例推荐**：[点击查看小红书示例笔记](https://www.xiaohongshu.com/explore/sample)\n"
            "- 当前所有推送时间均已切换为 **北京时间（UTC+8）**。"
        )
    else:
        test_title = f"XHS Radar Test Notification · {format_beijing_time(now, locale=locale)}"
        test_md = (
            "## Test Delivery\n\n"
            "This is a verification message from **XHS Radar**.\n\n"
            "- [Sample Xiaohongshu Note](https://www.xiaohongshu.com/explore/sample)"
        )
    sample_payload = NotificationPayload(
        report_id=0,
        title=test_title,
        summary_markdown=test_md,
        structured_json={},
        note_links=[
            {
                "title": "Sample Xiaohongshu Note",
                "url": "https://www.xiaohongshu.com/explore/sample",
            }
        ],
        created_at=now,
    )
    config = dict(ch.config_json or {})
    if ch.webhook_format and "webhook_format" not in config:
        config["webhook_format"] = ch.webhook_format

    now = datetime.now(UTC)
    try:
        adapter = notification_registry.get(ch.channel_type)
        res = await adapter.send(sample_payload, config, dry_run=dry_run)
        if not dry_run:
            ch.last_sent_at = now
            ch.last_error = None
            await session.commit()
        return ChannelTestResponse(
            ok=True,
            dry_run=dry_run,
            channel_type=ch.channel_type,
            preview=res.get("preview"),
            error=None,
        )
    except Exception as exc:
        safe_err = redact_sensitive_text(str(exc))
        if not dry_run:
            ch.last_error = safe_err
            await session.commit()
        return ChannelTestResponse(
            ok=False,
            dry_run=dry_run,
            channel_type=ch.channel_type,
            preview=None,
            error=safe_err,
        )


@router.delete("/{channel_id}", response_model=DeleteResponse)
async def delete_channel(
    channel_id: int,
    session: AsyncSession = Depends(get_db),
) -> DeleteResponse:
    ch = await session.get(NotificationChannel, channel_id)
    if ch is None:
        raise HTTPException(status_code=404, detail=f"Channel {channel_id} not found")
    await session.delete(ch)
    await session.commit()
    return DeleteResponse(deleted=True, id=channel_id)
