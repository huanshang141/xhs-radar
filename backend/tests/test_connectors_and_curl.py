"""Black-box & integration tests for curl_parser, ConnectorRegistry, and XiaohongshuConnector."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import default_connector_registry
from app.connectors.base import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorRateLimitError,
    CredentialContext,
    NormalizedNote,
)
from app.connectors.mock_xhs import MockXiaohongshuConnector
from app.connectors.rss_stub import RssStubConnector
from app.connectors.xiaohongshu import XiaohongshuConnector
from app.models.entities import Topic
from app.services.crawler import crawl_topic_by_id
from app.services.curl_parser import parse_curl_or_cookie, sanitize_headers

SYNTHETIC_COOKIE = "a1=synth_a1_token_12345; web_session=synth_session_67890; webId=synth_webid"


def test_curl_parser_strips_transient_headers_and_preserves_browser_headers() -> None:
    sample_curl = (
        "curl 'https://edith.xiaohongshu.com/api/sns/web/worldcup/note/seo' \\\n"
        "  -H 'accept: application/json, text/plain, */*' \\\n"
        "  -H 'accept-language: zh-CN,zh;q=0.9' \\\n"
        "  -H 'content-length: 39' \\\n"
        "  -H 'cookie: a1=test_a1_val; web_session=test_ws_val; gid=test_gid' \\\n"
        "  -H 'origin: https://www.xiaohongshu.com' \\\n"
        "  -H 'referer: https://www.xiaohongshu.com/' \\\n"
        "  -H 'sec-ch-ua: \"Chromium\";v=\"131\"' \\\n"
        "  -H 'sec-ch-ua-platform: \"Windows\"' \\\n"
        "  -H 'user-agent: Mozilla/5.0 TestAgent/1.0' \\\n"
        "  -H 'x-b3-traceid: deadbeef1234' \\\n"
        "  -H 'x-s: XYS_transient_signature' \\\n"
        "  -H 'x-s-common: transient_common' \\\n"
        "  -H 'x-t: 1700000000000' \\\n"
        "  -H 'x-xray-traceid: trace_xyz' \\\n"
        "  -H 'xy-direction: 99' \\\n"
        "  -H 'x-rap-param: rap_abc' \\\n"
        "  --data-raw '{\"note_ids\":[\"123\"]}'"
    )

    parsed = parse_curl_or_cookie(raw_input=sample_curl)
    assert parsed.detected_auth_type == "curl"
    assert "a1=test_a1_val" in parsed.cookie_str
    assert "web_session=test_ws_val" in parsed.cookie_str
    assert parsed.headers["user-agent"] == "Mozilla/5.0 TestAgent/1.0"
    assert parsed.headers["sec-ch-ua"] == '"Chromium";v="131"'
    assert parsed.headers["sec-ch-ua-platform"] == '"Windows"'
    assert parsed.headers["origin"] == "https://www.xiaohongshu.com"
    assert parsed.headers["referer"] == "https://www.xiaohongshu.com/"

    for transient in (
        "x-s",
        "x-s-common",
        "x-t",
        "x-b3-traceid",
        "x-xray-traceid",
        "xy-direction",
        "x-rap-param",
        "content-length",
        "cookie",
    ):
        assert transient not in parsed.headers


def test_curl_parser_handles_raw_cookies_and_playwright_storage_state() -> None:
    raw = parse_curl_or_cookie(raw_input="Cookie: a1=abc123; web_session=ws999; a1=abc123")
    assert raw.detected_auth_type == "cookie"
    assert raw.cookie_str == "a1=abc123; web_session=ws999"

    storage_json = json.dumps(
        {
            "cookies": [
                {"name": "a1", "value": "pw_a1", "domain": ".xiaohongshu.com"},
                {"name": "web_session", "value": "pw_ws", "domain": ".xiaohongshu.com"},
            ],
            "headers": {"User-Agent": "PlaywrightUA/1.0", "X-S": "stale_sig"},
        }
    )
    pw_parsed = parse_curl_or_cookie(raw_input=storage_json)
    assert pw_parsed.detected_auth_type == "playwright_storage"
    assert pw_parsed.cookie_str == "a1=pw_a1; web_session=pw_ws"
    assert pw_parsed.headers["user-agent"] == "PlaywrightUA/1.0"
    assert "x-s" not in pw_parsed.headers

    sanitized = sanitize_headers({"X-S": "bad", "X-Custom": "ignored", "Accept-Language": "en-US"})
    assert sanitized == {"accept-language": "en-US"}


def test_connector_registry_exposes_expected_connectors() -> None:
    listed = default_connector_registry.list_connectors()
    pairs = {(c["platform"], c["mode"]) for c in listed}
    assert ("xiaohongshu", "live_api") in pairs
    assert ("xiaohongshu", "fixture") in pairs
    assert ("rss", "rss_stub") in pairs

    assert isinstance(default_connector_registry.get("xiaohongshu", "live_api"), XiaohongshuConnector)
    assert isinstance(default_connector_registry.get("xiaohongshu", "fixture"), MockXiaohongshuConnector)
    assert isinstance(default_connector_registry.get("rss", "rss_stub"), RssStubConnector)

    with pytest.raises(KeyError):
        default_connector_registry.get("unknown_platform", "live_api")


@pytest.mark.asyncio
async def test_xhs_verify_auth_status_mapping() -> None:
    cred = CredentialContext(cookie_str=SYNTHETIC_COOKIE)

    # 1. Valid 200 success=True non-guest
    async def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/sns/web/v1/user/selfinfo"
        for h in ("x-s", "x-s-common", "x-t", "x-b3-traceid", "x-xray-traceid", "xy-direction"):
            assert h in request.headers, f"Missing xhshow header {h}"
        return httpx.Response(
            200,
            json={"success": True, "code": 0, "data": {"user_id": "u_123", "nickname": "Tester"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as client:
        conn = XiaohongshuConnector(http_client=client)
        res = await conn.verify_auth(cred)
        assert res.valid is True
        assert res.status == "valid"
        assert res.details["user_id"] == "u_123"

    # 2. HTTP 401 -> expired
    async def unauth_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"success": False, "msg": "Unauthorized"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(unauth_handler)) as client:
        res = await XiaohongshuConnector(http_client=client).verify_auth(cred)
        assert res.valid is False
        assert res.status == "expired"

    # 3. HTTP 200 with code=-100 -> expired
    async def code_expired_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"success": False, "code": -100, "msg": "Login required"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(code_expired_handler)) as client:
        res = await XiaohongshuConnector(http_client=client).verify_auth(cred)
        assert res.valid is False
        assert res.status == "expired"

    # 4. HTTP 406 / 461 / code=300015 -> rate_limited
    for status_code, body in [
        (406, {"success": False, "msg": "Risk control"}),
        (461, {"success": False, "msg": "Captcha required"}),
        (200, {"success": False, "code": 300015, "msg": "Rate limited"}),
    ]:
        async def rl_handler(_req: httpx.Request, sc: int = status_code, b: dict[str, Any] = body) -> httpx.Response:
            return httpx.Response(sc, json=b)

        async with httpx.AsyncClient(transport=httpx.MockTransport(rl_handler)) as client:
            res = await XiaohongshuConnector(http_client=client).verify_auth(cred)
            assert res.valid is False
            assert res.status == "rate_limited"

    # 5. Missing a1 token -> expired without network call
    res_no_a1 = await XiaohongshuConnector().verify_auth(CredentialContext(cookie_str="web_session=abc"))
    assert res_no_a1.valid is False
    assert res_no_a1.status == "expired"


@pytest.mark.asyncio
async def test_xhs_search_feed_and_seo_fallback_and_xhshow_headers() -> None:
    recorded_requests: list[tuple[str, dict[str, str]]] = []
    cred = CredentialContext(cookie_str=SYNTHETIC_COOKIE)

    async def handler(request: httpx.Request) -> httpx.Response:
        recorded_requests.append((request.url.path, dict(request.headers)))
        if request.url.path == "/api/sns/web/v1/search/notes":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "code": 0,
                    "data": {
                        "items": [
                            {"model_type": "hot_query", "id": "ignored"},
                            {
                                "id": "note_alpha_001",
                                "xsec_token": "tok_alpha",
                                "note_card": {
                                    "display_title": "AI Agent 工作流实测",
                                    "desc": "",
                                    "type": "normal",
                                    "user": {"user_id": "u1", "nickname": "AuthorOne"},
                                    "interact_info": {
                                        "liked_count": "1.2万",
                                        "collected_count": "340",
                                        "comment_count": "45",
                                        "share_count": "12",
                                    },
                                    "time": 1733300000000,
                                },
                            },
                        ]
                    },
                },
            )
        if request.url.path == "/api/sns/web/v1/feed":
            # Reject /v1/feed to force fallback to /worldcup/note/seo
            return httpx.Response(461, json={"success": False, "code": 300015, "msg": "captcha"})
        if request.url.path == "/api/sns/web/worldcup/note/seo":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "code": 0,
                    "data": [
                        {
                            "note_card": {
                                "title": "AI Agent 工作流实测",
                                "desc": "SEO fallback body content with detailed notes.",
                                "type": "normal",
                                "user": {"user_id": "u1", "nickname": "AuthorOne"},
                                "interact_info": {
                                    "liked_count": 12050,
                                    "collected_count": 350,
                                    "comment_count": 48,
                                    "share_count": 15,
                                },
                                "tag_list": [{"name": "AI"}, {"name": "效率"}],
                            }
                        }
                    ],
                },
            )
        return httpx.Response(404, json={"success": False})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        conn = XiaohongshuConnector(http_client=client)
        notes = await conn.search_notes("AI Agent", 10, cred)
        assert len(notes) == 1
        assert notes[0].platform_note_id == "note_alpha_001"
        assert notes[0].likes == 12000
        assert "xsec_token=tok_alpha" in notes[0].note_url

        # Verify x-rap-param attached for /v1/search/notes
        search_headers = recorded_requests[0][1]
        assert "x-s" in search_headers
        assert "x-s-common" in search_headers
        assert "x-t" in search_headers
        assert "x-rap-param" in search_headers

        # fetch_note_detail falls back from /v1/feed (461) to /worldcup/note/seo (200)
        detail = await conn.fetch_note_detail("note_alpha_001", cred, xsec_token="tok_alpha")
        assert detail is not None
        assert detail.content == "SEO fallback body content with detailed notes."
        assert detail.tags == ["AI", "效率"]
        assert [p for p, _ in recorded_requests] == [
            "/api/sns/web/v1/search/notes",
            "/api/sns/web/v1/feed",
            "/api/sns/web/worldcup/note/seo",
        ]


@pytest.mark.asyncio
async def test_xhs_rate_limit_error_and_partial_crawl_degradation(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When search succeeds but detail fetch fails for a subset of notes, CrawlRun ends 'partial' and keeps notes."""

    class PartialFailureConnector(MockXiaohongshuConnector):
        async def search_notes(
            self,
            keyword: str,
            limit: int,
            credential: CredentialContext,
        ) -> list[NormalizedNote]:
            return [
                NormalizedNote(
                    platform="xiaohongshu",
                    platform_note_id="partial_ok_1",
                    title="Note With Empty Desc 1",
                    content="",
                    note_url="https://www.xiaohongshu.com/explore/partial_ok_1",
                    xsec_token="tok1",
                    likes=100,
                    collects=40,
                    comments=10,
                    shares=5,
                    matched_keyword=keyword,
                ),
                NormalizedNote(
                    platform="xiaohongshu",
                    platform_note_id="partial_fail_2",
                    title="Note With Empty Desc 2",
                    content="",
                    note_url="https://www.xiaohongshu.com/explore/partial_fail_2",
                    xsec_token="tok2",
                    likes=80,
                    collects=20,
                    comments=5,
                    shares=2,
                    matched_keyword=keyword,
                ),
            ]

        async def fetch_note_detail(
            self,
            note_id: str,
            credential: CredentialContext,
            xsec_token: str | None = None,
        ) -> NormalizedNote | None:
            if note_id == "partial_fail_2":
                raise ConnectorRateLimitError("Captcha 461 on detail endpoint")
            return NormalizedNote(
                platform="xiaohongshu",
                platform_note_id=note_id,
                title="Note With Empty Desc 1",
                content="Enriched body content from detail call.",
                note_url=f"https://www.xiaohongshu.com/explore/{note_id}",
                likes=120,
                collects=45,
                comments=12,
                shares=6,
            )

    from app.connectors import ConnectorRegistry

    custom_registry = ConnectorRegistry()
    custom_registry.register(("xiaohongshu", "live_api"), PartialFailureConnector)

    topic = Topic(
        name="Partial Degradation Topic",
        platform="xiaohongshu",
        keywords_json=["AI"],
        connector_mode="live_api",
        max_notes_per_run=10,
        enabled=True,
    )
    db_session.add(topic)
    await db_session.commit()
    await db_session.refresh(topic)

    run, new_notes, updated_notes = await crawl_topic_by_id(
        db_session, topic.id, registry=custom_registry
    )
    assert run.status == "partial"
    assert run.notes_fetched == 2
    assert new_notes == 2
    assert updated_notes == 0
    assert run.error_message is not None
    assert "Skipped detail enrichment for 1 notes" in run.error_message

    # Also test ConnectorError / ConnectorAuthError raising on 401/406 in search_notes
    async def err_401(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"success": False, "code": -100})

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_401)) as client:
        with pytest.raises(ConnectorAuthError):
            await XiaohongshuConnector(http_client=client).search_notes(
                "coffee", 5, CredentialContext(cookie_str=SYNTHETIC_COOKIE)
            )

    async def err_500(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"success": False, "msg": "upstream error"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(err_500)) as client:
        with pytest.raises(ConnectorError):
            await XiaohongshuConnector(http_client=client).search_notes(
                "coffee", 5, CredentialContext(cookie_str=SYNTHETIC_COOKIE)
            )


def test_curl_parser_handles_windows_cmd_caret_escaping() -> None:
    cmd_curl = (
        'curl --url ^"https://edith.xiaohongshu.com/api/sns/web/worldcup/note/seo^" ^\n'
        '     -H ^"accept: application/json, text/plain, */*^" ^\n'
        '     -H ^"accept-language: zh-CN,zh;q=0.9^" ^\n'
        '     -b ^"gid=synth_gid_123; a1=synth_a1_val; web_session=synth_ws_val; '
        'unread=^{^%^22ub^%^22:^%^22note1^%^22^%^2C^%^22uc^%^22:5^}^" ^\n'
        '     -H ^"origin: https://www.xiaohongshu.com^" ^\n'
        '     -H ^"referer: https://www.xiaohongshu.com/^" ^\n'
        '     -H ^"sec-ch-ua: ^\\^"Chromium^\\^";v=^\\^"158^\\^"^" ^\n'
        '     -H ^"user-agent: Mozilla/5.0 ^(Windows NT 10.0; Win64; x64^) Edge/158.0^" ^\n'
        '     -H ^"x-b3-traceid: deadbeef1234^" ^\n'
        '     -H ^"x-s: XYS_transient_sig^" ^\n'
        '     -H ^"x-s-common: transient_common^" ^\n'
        '     -H ^"x-t: 1700000000000^" ^\n'
        '     -H ^"xy-direction: 7^" ^\n'
        '     --data-raw ^"^{^\\^"note_ids^\\^":^[^\\^"6b03197f^\\^"^]^}^"'
    )
    from app.services.curl_parser import parse_cookie_dict

    parsed = parse_curl_or_cookie(raw_input=cmd_curl)
    assert parsed.detected_auth_type == "curl"
    cookies = parse_cookie_dict(parsed.cookie_str)
    assert cookies["gid"] == "synth_gid_123"
    assert cookies["a1"] == "synth_a1_val"
    assert cookies["web_session"] == "synth_ws_val"
    assert cookies["unread"] == "{%22ub%22:%22note1%22%2C%22uc%22:5}"
    assert not any(k.startswith("^") for k in cookies)

    assert parsed.headers["user-agent"] == "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Edge/158.0"
    assert parsed.headers["sec-ch-ua"] == '"Chromium";v="158"'
    assert parsed.headers["origin"] == "https://www.xiaohongshu.com"
    assert not any(k.startswith("^") for k in parsed.headers)
    for transient in ("x-s", "x-s-common", "x-t", "x-b3-traceid", "xy-direction", "cookie"):
        assert transient not in parsed.headers


@pytest.mark.asyncio
async def test_xhs_shared_count_image_urls_and_empty_seo_does_not_mask_rate_limit() -> None:
    cred = CredentialContext(cookie_str=SYNTHETIC_COOKIE)

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/sns/web/v1/search/notes":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "code": 0,
                    "data": {
                        "items": [
                            {
                                "id": "note_img_001",
                                "xsec_token": "tok_img_1",
                                "note_card": {
                                    "display_title": "图集测试",
                                    "type": "normal",
                                    "user": {"user_id": "u1", "nickname": "Tester"},
                                    "interact_info": {
                                        "liked_count": "10",
                                        "collected_count": "5",
                                        "comment_count": "2",
                                        "shared_count": "17",
                                    },
                                    "image_list": [
                                        {
                                            "url_pre": "http://sns-webpic-qc.xhscdn.com/prv_1",
                                            "info_list": [
                                                {"image_scene": "WB_PRV", "url": "http://sns-webpic-qc.xhscdn.com/prv_1"},
                                                {"image_scene": "WB_DFT", "url": "http://sns-webpic-qc.xhscdn.com/dft_1"},
                                            ],
                                        },
                                        {
                                            "url_default": "http://sns-webpic-qc.xhscdn.com/dft_2",
                                        },
                                    ],
                                },
                            }
                        ]
                    },
                },
            )
        if request.url.path == "/api/sns/web/v1/feed":
            return httpx.Response(461, json={"success": False, "code": 300015, "msg": "captcha"})
        if request.url.path == "/api/sns/web/worldcup/note/seo":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "code": 0,
                    "data": {
                        "items": [
                            {
                                "note_id": "note_img_001",
                                "indexable": False,
                                "robots": "noindex,nofollow,nosnippet",
                                "reason": "not_in_allowlist",
                            }
                        ]
                    },
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        conn = XiaohongshuConnector(http_client=client)
        notes = await conn.search_notes("港卡", 10, cred)
        assert len(notes) == 1
        assert notes[0].shares == 17
        assert notes[0].image_urls == [
            "https://sns-webpic-qc.xhscdn.com/dft_1",
            "https://sns-webpic-qc.xhscdn.com/dft_2",
        ]
        assert notes[0].cover_url == "https://sns-webpic-qc.xhscdn.com/dft_1"

        # Empty allowlist SEO response must NOT swallow the 461 ConnectorRateLimitError from /v1/feed
        with pytest.raises(ConnectorRateLimitError):
            await conn.fetch_note_detail("note_img_001", cred, xsec_token="tok_img_1")
