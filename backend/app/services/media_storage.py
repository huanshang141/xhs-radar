"""Local note image download, validation, and safe path resolution service."""

from __future__ import annotations

import asyncio
import io
import logging
import os
import random
import re
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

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


def _flatten_for_jpeg(img: Image.Image) -> Image.Image:
    """Convert any PIL image mode (including alpha/palette) to opaque RGB for JPEG."""
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def _encode_pil_image(
    img: Image.Image,
    target_mime: str,
    *,
    max_bytes: int | None,
) -> tuple[bytes, str] | None:
    """Encode a PIL image to bytes, falling back to JPEG compression if over max_bytes."""
    normalized_mime = (target_mime or "image/webp").split(";", 1)[0].strip().lower()
    if normalized_mime == "image/jpg":
        normalized_mime = "image/jpeg"

    buf = io.BytesIO()
    if normalized_mime == "image/webp":
        to_save = img
        if img.mode == "P":
            to_save = img.convert("RGBA" if "transparency" in img.info else "RGB")
        elif img.mode == "CMYK" or img.mode not in ("RGB", "RGBA"):
            to_save = img.convert("RGBA" if "A" in img.getbands() else "RGB")
        to_save.save(buf, format="WEBP", quality=85, method=4)
        out_mime = "image/webp"
    elif normalized_mime == "image/jpeg":
        _flatten_for_jpeg(img).save(buf, format="JPEG", quality=85, optimize=True)
        out_mime = "image/jpeg"
    elif normalized_mime == "image/png":
        to_save = img.convert("RGB") if img.mode == "CMYK" else img
        to_save.save(buf, format="PNG", optimize=True)
        out_mime = "image/png"
    else:
        to_save = img.convert("RGBA" if ("A" in img.getbands() or "transparency" in img.info) else "RGB")
        to_save.save(buf, format="WEBP", quality=85, method=4)
        out_mime = "image/webp"

    encoded = buf.getvalue()
    if max_bytes is None or len(encoded) <= max_bytes:
        return encoded, out_mime

    rgb_img = _flatten_for_jpeg(img)
    for quality in (80, 65, 50):
        fallback_buf = io.BytesIO()
        rgb_img.save(fallback_buf, format="JPEG", quality=quality, optimize=True)
        fallback_bytes = fallback_buf.getvalue()
        if len(fallback_bytes) <= max_bytes:
            return fallback_bytes, "image/jpeg"

    return None


def prepare_image_for_llm(
    raw_bytes: bytes,
    mime_type: str,
    *,
    max_dimension: int | None = None,
    max_bytes: int | None = None,
) -> tuple[bytes, str, bool] | None:
    """Ensure an image fits within LLM provider dimension/byte limits, resizing proportionally."""
    if not raw_bytes:
        return None

    settings = get_settings()
    max_dim = max(
        1,
        int(max_dimension if max_dimension is not None else settings.LLM_IMAGE_MAX_DIMENSION),
    )
    max_bytes_limit = (
        int(max_bytes) if max_bytes is not None else int(settings.MAX_IMAGE_FILE_BYTES)
    )

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            width, height = img.size
            if width <= max_dim and height <= max_dim:
                if max_bytes_limit is None or len(raw_bytes) <= max_bytes_limit:
                    return raw_bytes, mime_type, False
                encoded = _encode_pil_image(img, mime_type, max_bytes=max_bytes_limit)
                if encoded is None:
                    logger.warning(
                        "Skipped image exceeding max_bytes (%d > %d) even after re-encoding",
                        len(raw_bytes),
                        max_bytes_limit,
                    )
                    return None
                return encoded[0], encoded[1], True

            if getattr(img, "is_animated", False):
                img.seek(0)
            transposed = ImageOps.exif_transpose(img)
            width, height = transposed.size
            if width <= max_dim and height <= max_dim:
                if max_bytes_limit is None or len(raw_bytes) <= max_bytes_limit:
                    return raw_bytes, mime_type, False
                encoded = _encode_pil_image(transposed, mime_type, max_bytes=max_bytes_limit)
                if encoded is None:
                    return None
                return encoded[0], encoded[1], True

            scale = max_dim / max(width, height)
            new_w = max(1, min(max_dim, round(width * scale)))
            new_h = max(1, min(max_dim, round(height * scale)))
            resized = transposed.resize((new_w, new_h), Image.Resampling.LANCZOS)
            encoded = _encode_pil_image(resized, mime_type, max_bytes=max_bytes_limit)
            if encoded is None:
                logger.warning(
                    "Skipped oversized image (%dx%d) that could not fit within %d bytes",
                    width,
                    height,
                    max_bytes_limit,
                )
                return None

            out_bytes, out_mime = encoded
            logger.info(
                "Resized oversized LLM image from %dx%d to %dx%d (%s -> %s, %d -> %d bytes)",
                width,
                height,
                new_w,
                new_h,
                mime_type,
                out_mime,
                len(raw_bytes),
                len(out_bytes),
            )
            return out_bytes, out_mime, True
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        logger.warning("Skipped unreadable or invalid image (%s): %s", mime_type, exc)
        return None
