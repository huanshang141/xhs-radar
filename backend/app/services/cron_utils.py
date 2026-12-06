"""Cron validation, human-readable descriptions (zh-CN / en-US), and next-run previews."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.triggers.cron import CronTrigger
from croniter import croniter

_WEEKDAY_ZH = {
    "0": "周日",
    "1": "周一",
    "2": "周二",
    "3": "周三",
    "4": "周四",
    "5": "周五",
    "6": "周六",
    "7": "周日",
    "sun": "周日",
    "mon": "周一",
    "tue": "周二",
    "wed": "周三",
    "thu": "周四",
    "fri": "周五",
    "sat": "周六",
}

_WEEKDAY_EN = {
    "0": "Sun",
    "1": "Mon",
    "2": "Tue",
    "3": "Wed",
    "4": "Thu",
    "5": "Fri",
    "6": "Sat",
    "7": "Sun",
    "sun": "Sun",
    "mon": "Mon",
    "tue": "Tue",
    "wed": "Wed",
    "thu": "Thu",
    "fri": "Fri",
    "sat": "Sat",
}


def validate_cron_and_timezone(cron_expr: str, timezone: str = "Asia/Shanghai") -> tuple[str, ZoneInfo]:
    expr = cron_expr.strip()
    if not expr:
        raise ValueError("Cron expression cannot be empty")
    try:
        tz = ZoneInfo(timezone.strip() or "Asia/Shanghai")
    except (ZoneInfoNotFoundError, Exception) as exc:
        raise ValueError(f"Invalid timezone {timezone!r}: {exc}") from exc

    try:
        CronTrigger.from_crontab(expr, timezone=tz)
    except ValueError as exc:
        raise ValueError(f"Invalid 5-field cron expression {expr!r}: {exc}") from exc
    return expr, tz


def _format_hhmm(hour_str: str, minute_str: str) -> str | None:
    if not (hour_str.isdigit() and minute_str.isdigit()):
        return None
    h = int(hour_str)
    m = int(minute_str)
    if 0 <= h <= 23 and 0 <= m <= 59:
        return f"{h:02d}:{m:02d}"
    return None


def describe_cron(cron_expr: str, timezone: str = "Asia/Shanghai") -> dict[str, str]:
    expr, _ = validate_cron_and_timezone(cron_expr, timezone)
    parts = expr.split()
    minute, hour, dom, month, dow = parts

    if minute.startswith("*/") and hour == "*" and dom == "*" and month == "*" and dow == "*":
        step = minute[2:]
        return {
            "zh-CN": f"每隔 {step} 分钟执行一次（{timezone}）",
            "en-US": f"Every {step} minutes ({timezone})",
        }

    if minute.isdigit() and hour.startswith("*/") and dom == "*" and month == "*" and dow == "*":
        step = hour[2:]
        m_pad = f"{int(minute):02d}"
        return {
            "zh-CN": f"每隔 {step} 小时的第 {m_pad} 分执行（{timezone}）",
            "en-US": f"Every {step} hours at :{m_pad} ({timezone})",
        }

    if minute.isdigit() and hour == "*" and dom == "*" and month == "*" and dow == "*":
        m_pad = f"{int(minute):02d}"
        return {
            "zh-CN": f"每小时的第 {m_pad} 分执行（{timezone}）",
            "en-US": f"Every hour at :{m_pad} ({timezone})",
        }

    # Multiple hours per day: e.g. 0 9,21 * * *
    if minute.isdigit() and "," in hour and all(h.strip().isdigit() for h in hour.split(",")) and dom == "*" and month == "*" and dow == "*":
        times = [f"{int(h.strip()):02d}:{int(minute):02d}" for h in hour.split(",")]
        return {
            "zh-CN": f"每天 {'、'.join(times)} 执行（{timezone}）",
            "en-US": f"Daily at {', '.join(times)} ({timezone})",
        }

    hhmm = _format_hhmm(hour, minute)
    if hhmm and dom == "*" and month == "*":
        if dow == "*":
            return {
                "zh-CN": f"每天 {hhmm} 执行（{timezone}）",
                "en-US": f"Daily at {hhmm} ({timezone})",
            }
        if dow in ("1-5", "mon-fri"):
            return {
                "zh-CN": f"每个工作日（周一至周五）{hhmm} 执行（{timezone}）",
                "en-US": f"Weekdays (Mon–Fri) at {hhmm} ({timezone})",
            }
        dow_tokens = [tok.strip().lower() for tok in dow.split(",") if tok.strip()]
        if dow_tokens and all(t in _WEEKDAY_ZH for t in dow_tokens):
            zh_days = "、".join(_WEEKDAY_ZH[t] for t in dow_tokens)
            en_days = ", ".join(_WEEKDAY_EN[t] for t in dow_tokens)
            return {
                "zh-CN": f"每周 {zh_days} {hhmm} 执行（{timezone}）",
                "en-US": f"Weekly on {en_days} at {hhmm} ({timezone})",
            }

    if hhmm and dom.isdigit() and month == "*" and dow == "*":
        return {
            "zh-CN": f"每月 {int(dom)} 日 {hhmm} 执行（{timezone}）",
            "en-US": f"Monthly on day {int(dom)} at {hhmm} ({timezone})",
        }

    return {
        "zh-CN": f"按计划 [{expr}] 执行（{timezone}）",
        "en-US": f"Scheduled [{expr}] ({timezone})",
    }


def describe_interval(interval_minutes: int) -> dict[str, str]:
    mins = max(int(interval_minutes), 5)
    if mins % 60 == 0 and mins >= 60:
        hrs = mins // 60
        return {
            "zh-CN": f"每 {hrs} 小时执行一次",
            "en-US": f"Every {hrs} hour(s)",
        }
    return {
        "zh-CN": f"每 {mins} 分钟执行一次",
        "en-US": f"Every {mins} minute(s)",
    }


def preview_cron_runs(
    cron_expr: str,
    timezone: str = "Asia/Shanghai",
    count: int = 5,
) -> list[str]:
    expr, tz = validate_cron_and_timezone(cron_expr, timezone)
    base = datetime.now(tz)
    it = croniter(expr, base)
    runs: list[str] = []
    for _ in range(max(1, min(count, 10))):
        nxt = it.get_next(datetime)
        if nxt.tzinfo is None:
            nxt = nxt.replace(tzinfo=tz)
        runs.append(nxt.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z"))
    return runs


def compute_cron_next_utc(
    cron_expr: str,
    timezone: str = "Asia/Shanghai",
    now: datetime | None = None,
) -> datetime | None:
    try:
        expr, tz = validate_cron_and_timezone(cron_expr, timezone)
    except ValueError:
        return None
    ref = (now or datetime.now(UTC)).astimezone(tz)
    nxt = croniter(expr, ref).get_next(datetime)
    if nxt.tzinfo is None:
        nxt = nxt.replace(tzinfo=tz)
    return nxt.astimezone(UTC)
