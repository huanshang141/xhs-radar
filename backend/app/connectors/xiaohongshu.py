"""Live Xiaohongshu HTTP connector signed with xhshow."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from xhshow import SessionManager, Xhshow

from app.config import get_settings
from app.connectors.base import (
    AuthHealthResult,
    ConnectorAuthError,
    ConnectorError,
    ConnectorRateLimitError,
    CredentialContext,
    NormalizedNote,
    PlatformConnector,
)
from app.services.curl_parser import parse_cookie_dict, sanitize_headers

EDITH_BASE_URL = "https://edith.xiaohongshu.com"
ALLOWED_SEARCH_SORTS = frozenset({"general", "time_descending", "popularity_descending"})
_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def build_xhs_note_url(note_id: str, xsec_token: str | None = None) -> str:
    base = f"https://www.xiaohongshu.com/explore/{note_id}"
    if xsec_token:
        return f"{base}?xsec_token={quote(xsec_token, safe='')}&xsec_source=pc_search"
    return base


def _parse_count(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return max(int(value), 0)
    text = str(value).strip().lower().replace(",", "").replace("+", "")
    if not text:
        return 0
    multiplier = 1.0
    if text.endswith(("万", "w")):
        multiplier = 10000.0
        text = text[:-1]
    elif text.endswith("k"):
        multiplier = 1000.0
        text = text[:-1]
    match = re.search(r"[\d.]+", text)
    if not match:
        return 0
    try:
        return max(int(float(match.group(0)) * multiplier), 0)
    except ValueError:
        return 0


def _parse_epoch_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num <= 0:
        return None
    if num > 1e12:
        num /= 1000.0
    return datetime.fromtimestamp(num, tz=UTC)


def _parse_publish_time_text(text: Any, now: datetime | None = None) -> datetime | None:
    """Parse Xiaohongshu relative/short Chinese publish_time labels into UTC datetimes."""
    raw = str(text or "").strip()
    if not raw:
        return None
    cleaned = re.sub(r"^(?:编辑于|发布于)\s*", "", raw).strip()
    if not cleaned:
        return None

    ref_utc = now.astimezone(UTC) if now and now.tzinfo else (now.replace(tzinfo=UTC) if now else datetime.now(UTC))
    ref_local = ref_utc.astimezone(_SHANGHAI_TZ)

    if cleaned == "刚刚":
        return ref_utc

    m = re.match(r"^(\d+)\s*分钟前$", cleaned)
    if m:
        return ref_utc - timedelta(minutes=int(m.group(1)))

    m = re.match(r"^(\d+)\s*小时前$", cleaned)
    if m:
        return ref_utc - timedelta(hours=int(m.group(1)))

    m = re.match(r"^(\d+)\s*天前$", cleaned)
    if m:
        return ref_utc - timedelta(days=int(m.group(1)))

    m = re.match(r"^(今天|昨天)\s+(\d{1,2}):(\d{2})$", cleaned)
    if m:
        day_offset = 0 if m.group(1) == "今天" else 1
        target_date = (ref_local - timedelta(days=day_offset)).date()
        dt_local = datetime(
            target_date.year,
            target_date.month,
            target_date.day,
            int(m.group(2)),
            int(m.group(3)),
            tzinfo=_SHANGHAI_TZ,
        )
        return dt_local.astimezone(UTC)

    if cleaned == "昨天":
        target_date = (ref_local - timedelta(days=1)).date()
        return datetime(
            target_date.year, target_date.month, target_date.day, 12, 0, tzinfo=_SHANGHAI_TZ
        ).astimezone(UTC)

    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", cleaned)
    if m:
        try:
            dt_local = datetime(
                int(m.group(1)), int(m.group(2)), int(m.group(3)), 12, 0, tzinfo=_SHANGHAI_TZ
            )
            return dt_local.astimezone(UTC)
        except ValueError:
            return None

    m = re.match(r"^(\d{1,2})-(\d{1,2})$", cleaned)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = ref_local.year
        try:
            dt_local = datetime(year, month, day, 12, 0, tzinfo=_SHANGHAI_TZ)
        except ValueError:
            return None
        if dt_local > ref_local + timedelta(days=1):
            try:
                dt_local = datetime(year - 1, month, day, 12, 0, tzinfo=_SHANGHAI_TZ)
            except ValueError:
                return None
        return dt_local.astimezone(UTC)

    return None


def _extract_card_publish_time_with_precision(card: dict[str, Any]) -> tuple[datetime | None, bool]:
    dt = _parse_epoch_dt(card.get("time"))
    if dt is not None:
        return dt, True
    for tag in card.get("corner_tag_info") or []:
        if isinstance(tag, dict) and tag.get("type") == "publish_time":
            parsed = _parse_publish_time_text(tag.get("text"))
            if parsed is not None:
                return parsed, False
    return None, False


def _extract_card_publish_time(card: dict[str, Any]) -> datetime | None:
    dt, _ = _extract_card_publish_time_with_precision(card)
    return dt


def _normalize_cdn_url(url: Any) -> str | None:
    s = str(url or "").strip()
    if not s:
        return None
    if s.startswith("http://"):
        parts = s.split("/", 3)
        if len(parts) >= 3 and "xhscdn.com" in parts[2].lower():
            return "https://" + s[len("http://") :]
    return s


def _extract_image_urls(card: dict[str, Any]) -> list[str]:
    """Extract ordered, HTTPS-normalized image URLs from a Xiaohongshu note_card."""
    urls: list[str] = []
    for img in card.get("image_list") or []:
        if not isinstance(img, dict):
            continue
        info_list = img.get("info_list") or []
        by_scene: dict[str, str] = {}
        first_info_url: str | None = None
        for info in info_list:
            if not isinstance(info, dict):
                continue
            raw_u = str(info.get("url") or "").strip()
            if not raw_u:
                continue
            if first_info_url is None:
                first_info_url = raw_u
            scene = str(info.get("image_scene") or "").strip()
            if scene and scene not in by_scene:
                by_scene[scene] = raw_u

        chosen = (
            by_scene.get("WB_DFT")
            or str(img.get("url_default") or "").strip()
            or by_scene.get("WB_PRV")
            or str(img.get("url_pre") or "").strip()
            or str(img.get("url") or "").strip()
            or first_info_url
        )
        norm = _normalize_cdn_url(chosen)
        if norm and norm not in urls:
            urls.append(norm)

    if not urls:
        cover = card.get("cover") or {}
        if isinstance(cover, dict):
            fallback = _normalize_cdn_url(
                cover.get("url_default") or cover.get("url_pre") or cover.get("url")
            )
            if fallback:
                urls.append(fallback)
    return urls


def _extract_share_count(interact: dict[str, Any]) -> int:
    raw = interact.get("share_count")
    if raw is None:
        raw = interact.get("shared_count")
    return _parse_count(raw)


def _extract_tags(card: dict[str, Any]) -> list[str]:
    tags: list[str] = []
    for raw_tag in card.get("tag_list") or []:
        if isinstance(raw_tag, dict):
            name = str(raw_tag.get("name") or "").strip()
        else:
            name = str(raw_tag).strip()
        if name and name not in tags:
            tags.append(name)
    return tags


class XiaohongshuConnector(PlatformConnector):
    """Pure-Python Xiaohongshu connector using xhshow cryptographic request signing."""

    platform_name = "xiaohongshu"

    def __init__(
        self,
        *,
        sign_format: Literal["xys", "xyw"] | None = None,
        timeout: float | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        settings = get_settings()
        fmt = (sign_format or settings.XHS_SIGN_FORMAT or "xys").lower()
        self.sign_format: Literal["xys", "xyw"] = "xyw" if fmt == "xyw" else "xys"
        self.timeout = timeout if timeout is not None else settings.HTTP_TIMEOUT_SECONDS
        self._external_client = http_client
        self._signer = Xhshow()
        self._sessions: dict[str, SessionManager] = {}

    def _get_session(self, cookie_str: str) -> SessionManager:
        key = cookie_str or "__empty__"
        mgr = self._sessions.get(key)
        if mgr is None:
            if len(self._sessions) >= 32:
                oldest_key = next(iter(self._sessions))
                self._sessions.pop(oldest_key, None)
            mgr = SessionManager()
            self._sessions[key] = mgr
        return mgr

    def _validate_cookie(self, credential: CredentialContext) -> dict[str, str]:
        cookie_str = (credential.cookie_str or "").strip()
        if not cookie_str:
            raise ConnectorAuthError("Missing Xiaohongshu cookie string")
        parsed = parse_cookie_dict(cookie_str)
        if not parsed.get("a1"):
            raise ConnectorAuthError("Xiaohongshu cookie is missing required 'a1' token")
        return parsed

    def _build_headers(
        self,
        method: Literal["GET", "POST"],
        uri: str,
        credential: CredentialContext,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
        x_rap: bool = False,
    ) -> dict[str, str]:
        cookie_dict = self._validate_cookie(credential)
        user_id = cookie_dict.get("user_id")
        session_mgr = self._get_session(credential.cookie_str)

        if method == "GET":
            sig_headers = self._signer.sign_headers_get(
                uri=uri,
                cookies=cookie_dict,
                params=params,
                session=session_mgr,
                sign_format=self.sign_format,
                user_id=user_id,
                x_rap=x_rap,
            )
        else:
            sig_headers = self._signer.sign_headers_post(
                uri=uri,
                cookies=cookie_dict,
                payload=payload,
                session=session_mgr,
                sign_format=self.sign_format,
                user_id=user_id,
                x_rap=x_rap,
            )

        base_headers: dict[str, str] = {
            "user-agent": DEFAULT_USER_AGENT,
            "accept": "application/json, text/plain, */*",
            "accept-language": "zh-CN,zh;q=0.9,en;q=0.8",
            "origin": "https://www.xiaohongshu.com",
            "referer": "https://www.xiaohongshu.com/",
        }
        cleaned_cred_headers = sanitize_headers(credential.headers)
        base_headers.update(cleaned_cred_headers)
        if method == "POST":
            base_headers["content-type"] = "application/json;charset=UTF-8"
        base_headers["cookie"] = credential.cookie_str.strip()
        base_headers.update(sig_headers)
        return base_headers

    async def _request_json(
        self,
        method: Literal["GET", "POST"],
        uri: str,
        credential: CredentialContext,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
        x_rap: bool = False,
    ) -> tuple[int, dict[str, Any]]:
        headers = self._build_headers(
            method,
            uri,
            credential,
            params=params,
            payload=payload,
            x_rap=x_rap,
        )
        full_url = f"{EDITH_BASE_URL}{uri}"

        async def _send(client: httpx.AsyncClient) -> httpx.Response:
            if method == "GET":
                url = self._signer.build_url(full_url, params) if params else full_url
                return await client.get(url, headers=headers)
            body_bytes = self._signer.build_json_body(payload or {}).encode("utf-8")
            return await client.post(full_url, content=body_bytes, headers=headers)

        if self._external_client is not None:
            resp = await _send(self._external_client)
        else:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await _send(client)

        try:
            data = resp.json()
        except Exception:
            data = {"raw_text": resp.text[:400]}
        if not isinstance(data, dict):
            data = {"data": data}
        return resp.status_code, data

    def _classify_response(self, status_code: int, data: dict[str, Any]) -> AuthHealthResult | None:
        code = data.get("code")
        msg = str(data.get("msg") or data.get("message") or "")

        if status_code == 401 or code == -100:
            return AuthHealthResult(
                valid=False,
                status="expired",
                message=msg or "Xiaohongshu session expired or unauthenticated",
                details={"http_status": status_code, "code": code},
            )
        if status_code in (406, 461, 471) or code in (300015, 300031):
            return AuthHealthResult(
                valid=False,
                status="rate_limited",
                message=msg or f"Xiaohongshu risk control / captcha triggered (HTTP {status_code}, code={code})",
                details={"http_status": status_code, "code": code},
            )
        if status_code == 200 and data.get("success") is True:
            return None
        return AuthHealthResult(
            valid=False,
            status="error",
            message=msg or f"Xiaohongshu API returned HTTP {status_code} (code={code})",
            details={"http_status": status_code, "code": code},
        )

    async def verify_auth(self, credential: CredentialContext) -> AuthHealthResult:
        try:
            self._validate_cookie(credential)
        except ConnectorAuthError as exc:
            return AuthHealthResult(
                valid=False,
                status="expired",
                message=str(exc),
                details={},
            )

        try:
            status_code, data = await self._request_json(
                "GET",
                "/api/sns/web/v1/user/selfinfo",
                credential,
                x_rap=False,
            )
        except httpx.HTTPError as exc:
            return AuthHealthResult(
                valid=False,
                status="error",
                message=f"Network error contacting Xiaohongshu: {exc}",
                details={},
            )

        err = self._classify_response(status_code, data)
        if err is None:
            user_data = data.get("data") or {}
            if isinstance(user_data, dict) and user_data.get("guest") is True:
                return AuthHealthResult(
                    valid=False,
                    status="expired",
                    message="Xiaohongshu returned a guest session; please refresh logged-in cookies",
                    details={"http_status": status_code, "guest": True},
                )
            return AuthHealthResult(
                valid=True,
                status="valid",
                message="Xiaohongshu session verified successfully",
                details={
                    "http_status": status_code,
                    "user_id": user_data.get("user_id") if isinstance(user_data, dict) else None,
                    "nickname": user_data.get("nickname") if isinstance(user_data, dict) else None,
                },
            )

        # Fallback probe via SEO endpoint if selfinfo returned 404/unexpected error
        if err.status == "error" and status_code == 404:
            try:
                seo_status, seo_data = await self._request_json(
                    "POST",
                    "/api/sns/web/worldcup/note/seo",
                    credential,
                    payload={"note_ids": ["000000000000000000000000"]},
                    x_rap=False,
                )
                seo_err = self._classify_response(seo_status, seo_data)
                if seo_err is None:
                    return AuthHealthResult(
                        valid=True,
                        status="valid",
                        message="Xiaohongshu signed endpoint verified via fallback probe",
                        details={"http_status": seo_status, "probe": "note_seo"},
                    )
                return seo_err
            except httpx.HTTPError:
                pass

        return err

    def _raise_for_api_error(self, status_code: int, data: dict[str, Any]) -> None:
        err = self._classify_response(status_code, data)
        if err is None:
            return
        if err.status == "expired":
            raise ConnectorAuthError(err.message)
        if err.status == "rate_limited":
            raise ConnectorRateLimitError(err.message)
        raise ConnectorError(err.message)

    def _parse_search_item(self, item: dict[str, Any], keyword: str) -> NormalizedNote | None:
        model_type = str(item.get("model_type") or "note")
        if model_type in ("rec_query", "hot_query"):
            return None

        note_id = str(item.get("id") or "").strip()
        card = item.get("note_card") or {}
        if not isinstance(card, dict):
            card = {}
        if not note_id:
            note_id = str(card.get("note_id") or "").strip()
        if not note_id:
            return None

        xsec_token = item.get("xsec_token") or card.get("xsec_token")
        user = card.get("user") or {}
        interact = card.get("interact_info") or {}
        cover = card.get("cover") or {}

        title = str(card.get("display_title") or card.get("title") or "").strip()
        desc = str(card.get("desc") or "").strip()
        raw_type = str(card.get("type") or "normal").lower()
        note_type: Literal["normal", "video"] = "video" if raw_type == "video" else "normal"
        image_urls = _extract_image_urls(card)
        cover_url = _normalize_cdn_url(
            cover.get("url_default")
            or cover.get("url_pre")
            or cover.get("url")
        ) or (image_urls[0] if image_urls else None)
        published_at, published_is_exact = _extract_card_publish_time_with_precision(card)

        return NormalizedNote(
            platform=self.platform_name,
            platform_note_id=note_id,
            title=title,
            content=desc,
            note_type=note_type,
            author_id=str(user.get("user_id") or "") or None,
            author_name=str(user.get("nickname") or user.get("nick_name") or "") or None,
            note_url=build_xhs_note_url(note_id, xsec_token),
            xsec_token=str(xsec_token) if xsec_token else None,
            cover_url=cover_url,
            image_urls=image_urls,
            tags=_extract_tags(card),
            published_at=published_at,
            published_at_is_exact=published_is_exact,
            likes=_parse_count(interact.get("liked_count")),
            collects=_parse_count(interact.get("collected_count")),
            comments=_parse_count(interact.get("comment_count")),
            shares=_extract_share_count(interact),
            matched_keyword=keyword,
            raw_payload=item,
        )

    async def search_notes(
        self,
        keyword: str,
        limit: int,
        credential: CredentialContext,
        *,
        sort: str = "general",
    ) -> list[NormalizedNote]:
        self._validate_cookie(credential)
        page_size = min(max(limit, 1), 20)
        normalized_sort = sort if sort in ALLOWED_SEARCH_SORTS else "general"
        payload = {
            "keyword": keyword,
            "page": 1,
            "page_size": page_size,
            "search_id": self._signer.get_search_id(),
            "sort": normalized_sort,
            "note_type": 0,
            "ext_flags": [],
            "geo": "",
            "image_formats": ["jpg", "webp", "avif"],
        }
        status_code, data = await self._request_json(
            "POST",
            "/api/sns/web/v1/search/notes",
            credential,
            payload=payload,
            x_rap=True,
        )
        self._raise_for_api_error(status_code, data)

        items = ((data.get("data") or {}).get("items")) or []
        results: list[NormalizedNote] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            parsed = self._parse_search_item(item, keyword)
            if parsed is not None:
                results.append(parsed)
                if len(results) >= limit:
                    break
        return results

    async def _fetch_from_feed(
        self,
        note_id: str,
        credential: CredentialContext,
        xsec_token: str | None,
    ) -> NormalizedNote | None:
        payload = {
            "source_note_id": note_id,
            "image_formats": ["jpg", "webp", "avif"],
            "extra": {"need_body_topic": "1"},
            "xsec_source": "pc_search",
            "xsec_token": xsec_token or "",
        }
        status_code, data = await self._request_json(
            "POST",
            "/api/sns/web/v1/feed",
            credential,
            payload=payload,
            x_rap=True,
        )
        self._raise_for_api_error(status_code, data)
        items = ((data.get("data") or {}).get("items")) or []
        if not items:
            return None
        first = items[0] if isinstance(items[0], dict) else {}
        card = first.get("note_card") or first
        if not isinstance(card, dict):
            return None

        user = card.get("user") or {}
        interact = card.get("interact_info") or {}
        raw_type = str(card.get("type") or "normal").lower()
        note_type: Literal["normal", "video"] = "video" if raw_type == "video" else "normal"
        image_urls = _extract_image_urls(card)
        cover_url = image_urls[0] if image_urls else None
        published_at, published_is_exact = _extract_card_publish_time_with_precision(card)

        return NormalizedNote(
            platform=self.platform_name,
            platform_note_id=note_id,
            title=str(card.get("title") or card.get("display_title") or "").strip(),
            content=str(card.get("desc") or "").strip(),
            note_type=note_type,
            author_id=str(user.get("user_id") or "") or None,
            author_name=str(user.get("nickname") or "") or None,
            note_url=build_xhs_note_url(note_id, xsec_token),
            xsec_token=xsec_token,
            cover_url=cover_url,
            image_urls=image_urls,
            tags=_extract_tags(card),
            published_at=published_at,
            published_at_is_exact=published_is_exact,
            likes=_parse_count(interact.get("liked_count")),
            collects=_parse_count(interact.get("collected_count")),
            comments=_parse_count(interact.get("comment_count")),
            shares=_extract_share_count(interact),
            raw_payload=first,
        )

    async def _fetch_from_seo(
        self,
        note_id: str,
        credential: CredentialContext,
        xsec_token: str | None,
    ) -> NormalizedNote | None:
        status_code, data = await self._request_json(
            "POST",
            "/api/sns/web/worldcup/note/seo",
            credential,
            payload={"note_ids": [note_id]},
            x_rap=False,
        )
        self._raise_for_api_error(status_code, data)
        raw_data = data.get("data")
        note_obj: dict[str, Any] | None = None
        if isinstance(raw_data, list) and raw_data:
            note_obj = raw_data[0] if isinstance(raw_data[0], dict) else None
        elif isinstance(raw_data, dict):
            for key in ("notes", "items", "list"):
                if key in raw_data:
                    seq = raw_data.get(key)
                    if isinstance(seq, list):
                        note_obj = seq[0] if seq and isinstance(seq[0], dict) else None
                        break
            else:
                note_obj = raw_data

        if not note_obj:
            return None

        card = note_obj.get("note_card") if isinstance(note_obj.get("note_card"), dict) else note_obj
        user = card.get("user") or {}
        interact = card.get("interact_info") or {}
        title = str(card.get("title") or card.get("display_title") or "").strip()
        content = str(card.get("desc") or card.get("content") or "").strip()
        image_urls = _extract_image_urls(card)
        cover_url = image_urls[0] if image_urls else None
        if not title and not content and not cover_url and not image_urls:
            return None
        published_at, published_is_exact = _extract_card_publish_time_with_precision(card)
        return NormalizedNote(
            platform=self.platform_name,
            platform_note_id=note_id,
            title=title,
            content=content,
            note_type="video" if str(card.get("type") or "").lower() == "video" else "normal",
            author_id=str(user.get("user_id") or "") or None,
            author_name=str(user.get("nickname") or "") or None,
            note_url=build_xhs_note_url(note_id, xsec_token),
            xsec_token=xsec_token,
            cover_url=cover_url,
            image_urls=image_urls,
            tags=_extract_tags(card),
            published_at=published_at,
            published_at_is_exact=published_is_exact,
            likes=_parse_count(interact.get("liked_count")),
            collects=_parse_count(interact.get("collected_count")),
            comments=_parse_count(interact.get("comment_count")),
            shares=_extract_share_count(interact),
            raw_payload=note_obj,
        )

    async def fetch_note_detail(
        self,
        note_id: str,
        credential: CredentialContext,
        xsec_token: str | None = None,
    ) -> NormalizedNote | None:
        self._validate_cookie(credential)
        if xsec_token:
            try:
                res = await self._fetch_from_feed(note_id, credential, xsec_token)
                if res is not None:
                    return res
            except ConnectorAuthError:
                raise
            except (ConnectorRateLimitError, ConnectorError) as feed_exc:
                # Secondary fallback to SEO endpoint only if it yields actual note metadata
                seo_res = await self._fetch_from_seo(note_id, credential, xsec_token)
                if seo_res is not None:
                    return seo_res
                raise feed_exc

        return await self._fetch_from_seo(note_id, credential, xsec_token)

    async def fetch_note_comments(
        self,
        note_id: str,
        credential: CredentialContext,
        *,
        xsec_token: str | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """Fetch top hot comments for a note via Xiaohongshu comment/page endpoint."""
        self._validate_cookie(credential)
        params = {
            "note_id": note_id,
            "cursor": "",
            "top_comment_id": "",
            "image_formats": "jpg,webp,avif",
            "xsec_token": xsec_token or "",
        }
        status_code, data = await self._request_json(
            "GET",
            "/api/sns/web/v2/comment/page",
            credential,
            params=params,
        )
        self._raise_for_api_error(status_code, data)

        payload_data = data.get("data") or {}
        raw_comments = payload_data.get("comments") if isinstance(payload_data, dict) else []
        if not isinstance(raw_comments, list):
            return []

        parsed: list[dict[str, Any]] = []
        for item in raw_comments:
            if not isinstance(item, dict):
                continue
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            user_info = item.get("user_info") or {}
            author = (
                str(user_info.get("nickname") or "").strip()
                if isinstance(user_info, dict)
                else ""
            )
            likes = _parse_count(item.get("like_count"))
            create_time = _parse_epoch_dt(item.get("create_time"))
            parsed.append(
                {
                    "author": author or "匿名用户",
                    "content": content[:300],
                    "likes": likes,
                    "time": create_time.isoformat() if create_time else None,
                }
            )

        parsed.sort(key=lambda c: int(c.get("likes") or 0), reverse=True)
        return parsed[: max(int(limit), 1)]
