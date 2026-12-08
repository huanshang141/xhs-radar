"""Content blocklist service for filtering spam/marketing authors and keywords."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import AppSetting
from app.services.trends import ensure_utc

BLOCKLIST_KEY = "content_blocklist"

DEFAULT_BLOCKLIST: dict[str, Any] = {
    "enabled": True,
    "blocked_authors": [],
    "blocked_keywords": [],
}


def _dedupe_clean_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in values:
        item = str(raw or "").strip()
        if not item:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(item)
    return cleaned


def normalize_blocklist(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize blocklist settings, deduplicating case-insensitively."""
    src = raw if isinstance(raw, dict) else {}
    return {
        "enabled": bool(src.get("enabled", DEFAULT_BLOCKLIST["enabled"])),
        "blocked_authors": _dedupe_clean_list(src.get("blocked_authors")),
        "blocked_keywords": _dedupe_clean_list(src.get("blocked_keywords")),
    }


def is_note_blocked(note: Any, cfg: dict[str, Any]) -> bool:
    """Return True if note matches any blocked author or blocked keyword."""
    if not cfg.get("enabled", True):
        return False

    blocked_authors = {str(a).strip().lower() for a in cfg.get("blocked_authors") or [] if str(a).strip()}
    blocked_keywords = [str(k).strip().lower() for k in cfg.get("blocked_keywords") or [] if str(k).strip()]

    author_name = str(getattr(note, "author_name", None) or "").strip().lower()
    author_id = str(getattr(note, "author_id", None) or "").strip().lower()
    if blocked_authors and ((author_name and author_name in blocked_authors) or (author_id and author_id in blocked_authors)):
        return True

    if blocked_keywords:
        title = str(getattr(note, "title", None) or "").lower()
        content = str(getattr(note, "content", None) or "").lower()
        haystack = f"{title}\n{content}"
        if any(kw in haystack for kw in blocked_keywords):
            return True

    return False


async def get_blocklist_settings(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(AppSetting, BLOCKLIST_KEY)
    raw = row.value_json if (row and isinstance(row.value_json, dict)) else {}
    normalized = normalize_blocklist(raw)
    return {
        **normalized,
        "updated_at": ensure_utc(row.updated_at) if row is not None else None,
    }


async def save_blocklist_settings(
    session: AsyncSession,
    payload: dict[str, Any],
) -> dict[str, Any]:
    normalized = normalize_blocklist(payload)
    now = datetime.now(UTC)
    row = await session.get(AppSetting, BLOCKLIST_KEY)
    if row is None:
        row = AppSetting(key=BLOCKLIST_KEY, value_json=normalized, updated_at=now)
        session.add(row)
    else:
        row.value_json = normalized
        row.updated_at = now
    await session.commit()
    return await get_blocklist_settings(session)


async def add_blocked_author(session: AsyncSession, author: str) -> dict[str, Any]:
    cleaned = (author or "").strip()
    if not cleaned:
        raise ValueError("Author name cannot be empty")
    current = await get_blocklist_settings(session)
    authors = list(current["blocked_authors"])
    if cleaned.lower() not in {a.lower() for a in authors}:
        authors.append(cleaned)
    return await save_blocklist_settings(
        session,
        {
            "enabled": current["enabled"],
            "blocked_authors": authors,
            "blocked_keywords": current["blocked_keywords"],
        },
    )
