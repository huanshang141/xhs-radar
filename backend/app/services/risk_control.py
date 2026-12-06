"""Crawl anti-risk-control configuration and persistent cooldown circuit-breaker state."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import AppSetting
from app.services.trends import ensure_utc

RISK_CONTROL_KEY = "crawl_risk_control"
RISK_RUNTIME_KEY = "crawl_risk_runtime"

DEFAULT_RISK_CONTROL: dict[str, Any] = {
    "enabled": True,
    "keyword_delay_min_sec": 8.0,
    "keyword_delay_max_sec": 15.0,
    "detail_delay_min_sec": 4.0,
    "detail_delay_max_sec": 9.0,
    "max_detail_fetches_per_run": 10,
    "inter_topic_cooldown_sec": 20.0,
    "rate_limit_cooldown_minutes": 60,
    "schedule_jitter_seconds": 180,
    "skip_existing_detail_fetch": True,
}

RISK_CONTROL_PRESETS: list[dict[str, Any]] = [
    {
        "id": "conservative",
        "name_zh": "保守防风控（推荐）",
        "name_en": "Conservative Anti-Ban (Recommended)",
        "description_zh": "适合日常长期挂机监控，请求节奏慢且稳定，降低触发验证码与限流概率。",
        "description_en": "Slow, steady pacing ideal for unattended daily monitoring with low captcha risk.",
        "settings": dict(DEFAULT_RISK_CONTROL),
    },
    {
        "id": "stealth",
        "name_zh": "超慢隐蔽模式",
        "name_en": "Ultra-Slow Stealth",
        "description_zh": "适合新号、高频多主题或曾经触发过限流的账号，大幅拉长请求间隔与冷却时间。",
        "description_en": "Extended delays and strict detail caps for sensitive accounts or heavy schedules.",
        "settings": {
            "enabled": True,
            "keyword_delay_min_sec": 15.0,
            "keyword_delay_max_sec": 28.0,
            "detail_delay_min_sec": 8.0,
            "detail_delay_max_sec": 15.0,
            "max_detail_fetches_per_run": 6,
            "inter_topic_cooldown_sec": 45.0,
            "rate_limit_cooldown_minutes": 120,
            "schedule_jitter_seconds": 300,
            "skip_existing_detail_fetch": True,
        },
    },
    {
        "id": "balanced",
        "name_zh": "均衡标准模式",
        "name_en": "Balanced Standard",
        "description_zh": "兼顾采集速度与基础防风控，适合关键词较少、每天仅运行 1~2 次的场景。",
        "description_en": "Moderate delays suitable for low-frequency runs with few keywords.",
        "settings": {
            "enabled": True,
            "keyword_delay_min_sec": 4.0,
            "keyword_delay_max_sec": 8.0,
            "detail_delay_min_sec": 2.0,
            "detail_delay_max_sec": 5.0,
            "max_detail_fetches_per_run": 15,
            "inter_topic_cooldown_sec": 10.0,
            "rate_limit_cooldown_minutes": 30,
            "schedule_jitter_seconds": 90,
            "skip_existing_detail_fetch": True,
        },
    },
]


def _clamp_float(value: Any, default: float, min_val: float, max_val: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return round(min(max(num, min_val), max_val), 2)


def _clamp_int(value: Any, default: int, min_val: int, max_val: int) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(num, min_val), max_val)


def normalize_risk_control(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize and clamp risk control settings while ensuring min <= max."""
    src = raw if isinstance(raw, dict) else {}
    kw_min = _clamp_float(
        src.get("keyword_delay_min_sec"), DEFAULT_RISK_CONTROL["keyword_delay_min_sec"], 0.0, 120.0
    )
    kw_max = _clamp_float(
        src.get("keyword_delay_max_sec"), DEFAULT_RISK_CONTROL["keyword_delay_max_sec"], 0.0, 180.0
    )
    if kw_max < kw_min:
        kw_max = kw_min

    det_min = _clamp_float(
        src.get("detail_delay_min_sec"), DEFAULT_RISK_CONTROL["detail_delay_min_sec"], 0.0, 120.0
    )
    det_max = _clamp_float(
        src.get("detail_delay_max_sec"), DEFAULT_RISK_CONTROL["detail_delay_max_sec"], 0.0, 180.0
    )
    if det_max < det_min:
        det_max = det_min

    return {
        "enabled": bool(src.get("enabled", DEFAULT_RISK_CONTROL["enabled"])),
        "keyword_delay_min_sec": kw_min,
        "keyword_delay_max_sec": kw_max,
        "detail_delay_min_sec": det_min,
        "detail_delay_max_sec": det_max,
        "max_detail_fetches_per_run": _clamp_int(
            src.get("max_detail_fetches_per_run"),
            DEFAULT_RISK_CONTROL["max_detail_fetches_per_run"],
            1,
            100,
        ),
        "inter_topic_cooldown_sec": _clamp_float(
            src.get("inter_topic_cooldown_sec"),
            DEFAULT_RISK_CONTROL["inter_topic_cooldown_sec"],
            0.0,
            600.0,
        ),
        "rate_limit_cooldown_minutes": _clamp_int(
            src.get("rate_limit_cooldown_minutes"),
            DEFAULT_RISK_CONTROL["rate_limit_cooldown_minutes"],
            5,
            1440,
        ),
        "schedule_jitter_seconds": _clamp_int(
            src.get("schedule_jitter_seconds"),
            DEFAULT_RISK_CONTROL["schedule_jitter_seconds"],
            0,
            3600,
        ),
        "skip_existing_detail_fetch": bool(
            src.get("skip_existing_detail_fetch", DEFAULT_RISK_CONTROL["skip_existing_detail_fetch"])
        ),
    }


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


async def get_cooldown_status(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    ref = ensure_utc(now) or datetime.now(UTC)
    row = await session.get(AppSetting, RISK_RUNTIME_KEY)
    data = row.value_json if (row and isinstance(row.value_json, dict)) else {}
    cooldown_until = _parse_iso_dt(data.get("cooldown_until"))
    last_trigger_at = _parse_iso_dt(data.get("last_trigger_at"))
    last_trigger_reason = str(data.get("last_trigger_reason") or "").strip() or None

    if cooldown_until is not None and cooldown_until > ref:
        remaining = int((cooldown_until - ref).total_seconds())
        return {
            "cooldown_active": True,
            "cooldown_until": cooldown_until,
            "cooldown_remaining_seconds": max(remaining, 1),
            "last_trigger_reason": last_trigger_reason,
            "last_trigger_at": last_trigger_at,
        }

    return {
        "cooldown_active": False,
        "cooldown_until": None,
        "cooldown_remaining_seconds": 0,
        "last_trigger_reason": last_trigger_reason,
        "last_trigger_at": last_trigger_at,
    }


async def activate_cooldown(
    session: AsyncSession,
    minutes: int,
    reason: str,
    *,
    now: datetime | None = None,
) -> datetime:
    ref = ensure_utc(now) or datetime.now(UTC)
    safe_minutes = max(int(minutes), 1)
    until = ref + timedelta(minutes=safe_minutes)
    payload = {
        "cooldown_until": until.isoformat(),
        "last_trigger_reason": str(reason or "Rate limit triggered")[:500],
        "last_trigger_at": ref.isoformat(),
    }
    row = await session.get(AppSetting, RISK_RUNTIME_KEY)
    if row is None:
        row = AppSetting(key=RISK_RUNTIME_KEY, value_json=payload, updated_at=ref)
        session.add(row)
    else:
        row.value_json = payload
        row.updated_at = ref
    await session.commit()
    return until


async def clear_cooldown(session: AsyncSession) -> dict[str, Any]:
    now = datetime.now(UTC)
    row = await session.get(AppSetting, RISK_RUNTIME_KEY)
    if row is not None:
        existing = dict(row.value_json or {})
        existing["cooldown_until"] = None
        row.value_json = existing
        row.updated_at = now
        await session.commit()
    return await get_risk_control_settings(session)


async def get_risk_control_settings(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(AppSetting, RISK_CONTROL_KEY)
    raw = row.value_json if (row and isinstance(row.value_json, dict)) else {}
    normalized = normalize_risk_control(raw)
    cooldown = await get_cooldown_status(session)
    return {
        **normalized,
        **cooldown,
        "presets": RISK_CONTROL_PRESETS,
        "updated_at": ensure_utc(row.updated_at) if row is not None else None,
    }


async def save_risk_control_settings(
    session: AsyncSession,
    payload: dict[str, Any],
) -> dict[str, Any]:
    normalized = normalize_risk_control(payload)
    now = datetime.now(UTC)
    row = await session.get(AppSetting, RISK_CONTROL_KEY)
    if row is None:
        row = AppSetting(key=RISK_CONTROL_KEY, value_json=normalized, updated_at=now)
        session.add(row)
    else:
        row.value_json = normalized
        row.updated_at = now
    await session.commit()
    return await get_risk_control_settings(session)
