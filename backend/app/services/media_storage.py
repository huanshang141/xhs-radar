"""Local note image download, validation, and safe path resolution service."""

from __future__ import annotations

import asyncio
import logging
import os
import random
import re
from pathlib import Path
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

_DEFAULT_IMAGE_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

_IMAGE_HEADERS = {
    "User-Agent": _DEFAULT_IMAGE_UA,
    "Referer": "https://www.xiaohongshu.com/",
    "Accept": "image/webp,image/jpeg,image/png,image/*;q=0.8",
}

_CT_MAP: dict[str, tuple[str, str]] = {
    "image/webp": ("image/webp", "webp"),
    "image/jpeg": ("image/jpeg", "jpg"),
    "image/jpg": ("image/jpeg", "jpg"),
    "image/png": ("image/png", "png"),
    "image/gif": ("image/gif", "gif"),
}


def get_media_root() -> Path:
    """Return the resolved root directory for locally stored media files."""
    return Path(get_settings().MEDIA_DIR).expanduser().resolve()


def _safe_segment(value: str, fallback: str = "item") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", (value or "").strip())
    return cleaned[:120] or fallback


def detect_image_mime(data: bytes, content_type: str | None) -> tuple[str, str] | None:
    """Detect `(mime_type, file_ext)` from magic bytes, falling back to Content-Type."""
    if not data:
        return None
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("image/webp", "webp")
    if data.startswith(b"\xff\xd8\xff"):
        return ("image/jpeg", "jpg")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ("image/png", "png")
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ("image/gif", "gif")

    # Reject obvious HTML/JSON/XML error payloads even if mislabeled
    head = data[:64].lstrip().lower()
    if head.startswith((b"<", b"{", b"[")):
        return None

    ct = (content_type or "").split(";", 1)[0].strip().lower()
    return _CT_MAP.get(ct)


def resolve_local_image_path(rel_path: str) -> Path | None:
    """Safely resolve a relative media path under MEDIA_DIR, guarding against traversal."""
    if not rel_path or rel_path.startswith(("/", "\\")):
        return None
    root = get_media_root()
    try:
        candidate = (root / rel_path).resolve()
    except OSError:
        return None
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    return candidate


def existing_valid_local_images(local_images: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Filter stored local_images metadata down to entries whose files exist on disk."""
    valid: list[dict[str, Any]] = []
    for item in local_images or []:
        if not isinstance(item, dict):
            continue
        rel_path = str(item.get("rel_path") or "").strip()
        if not rel_path:
            continue
        if resolve_local_image_path(rel_path) is not None:
            valid.append(dict(item))
    return valid


async def download_note_images(
    platform: str,
    platform_note_id: str,
    image_urls: list[str],
    *,
    existing_local_images: list[dict[str, Any]] | None = None,
    max_images: int | None = None,
    force: bool = False,
    pacing: bool = False,
    http_client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Download note images to `<MEDIA_DIR>/notes/<platform>/<note_id>/` without cookies."""
    settings = get_settings()
    cap = max_images if max_images is not None else int(settings.MAX_IMAGES_PER_NOTE_DOWNLOAD)
    cap = max(cap, 1)
    max_bytes = int(settings.MAX_IMAGE_FILE_BYTES)

    targets = [str(u).strip() for u in (image_urls or []) if str(u).strip()][:cap]
    if not targets:
        return existing_valid_local_images(existing_local_images)

    if not force:
        valid_existing = existing_valid_local_images(existing_local_images)
        if len(valid_existing) >= len(targets):
            return valid_existing

    media_root = get_media_root()
    note_dir = (
        media_root
        / "notes"
        / _safe_segment(platform, "platform")
        / _safe_segment(platform_note_id, "note")
    )
    note_dir.mkdir(parents=True, exist_ok=True)

    sem = asyncio.Semaphore(2)

    async def _download_one(
        client: httpx.AsyncClient, idx: int, url: str
    ) -> dict[str, Any] | None:
        async with sem:
            if pacing and idx > 0:
                await asyncio.sleep(random.uniform(0.15, 0.35))
            try:
                resp = await client.get(url, headers=_IMAGE_HEADERS)
            except httpx.HTTPError as exc:
                logger.warning("Failed to download image %s for %s: %s", idx, platform_note_id, exc)
                return None

            if resp.status_code != 200:
                logger.warning(
                    "Image CDN returned HTTP %s for %s[%s]",
                    resp.status_code,
                    platform_note_id,
                    idx,
                )
                return None

            data = resp.content
            if not data or len(data) > max_bytes:
                logger.warning(
                    "Skipped image %s for %s due to invalid size (%s bytes)",
                    idx,
                    platform_note_id,
                    len(data),
                )
                return None

            detected = detect_image_mime(data, resp.headers.get("content-type"))
            if detected is None:
                logger.warning(
                    "Skipped image %s for %s due to unsupported content-type/magic (%s)",
                    idx,
                    platform_note_id,
                    resp.headers.get("content-type"),
                )
                return None

            mime_type, ext = detected
            filename = f"img_{idx:02d}.{ext}"
            dest = note_dir / filename
            tmp_dest = note_dir / f".{filename}.{os.getpid()}.tmp"
            tmp_dest.write_bytes(data)
            os.replace(tmp_dest, dest)

            rel_posix = dest.relative_to(media_root).as_posix()
            return {
                "index": idx,
                "rel_path": rel_posix,
                "mime_type": mime_type,
                "size_bytes": len(data),
                "source_url": url,
            }

    if http_client is not None:
        raw_results = await asyncio.gather(
            *(_download_one(http_client, idx, url) for idx, url in enumerate(targets))
        )
    else:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            raw_results = await asyncio.gather(
                *(_download_one(client, idx, url) for idx, url in enumerate(targets))
            )

    downloaded = [r for r in raw_results if r is not None]
    downloaded.sort(key=lambda item: int(item["index"]))
    if downloaded:
        return downloaded
    return existing_valid_local_images(existing_local_images)
