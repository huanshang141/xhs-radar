"""Tests for report generation, duplicate/empty-report suppression, EmailSmtpChannel, and WebhookChannel."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import smtplib
import ssl
import threading
import urllib.parse
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base import CredentialContext, NormalizedNote, PlatformConnector
from app.connectors.registry import ConnectorRegistry
from app.models.entities import Note, NotificationChannel, ReportItem, Topic, TopicNote
from app.notifications.base import NotificationPayload
from app.notifications.email_smtp import EmailSmtpChannel, _resolve_smtp_security
from app.notifications.webhook import WebhookChannel
from app.services.crawler import crawl_topic_by_id
from app.services.reporting import NoCandidateNotesError, generate_report


@contextmanager
def run_mock_http_server() -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """Start an ephemeral local ThreadingHTTPServer recording all POST payloads."""
    captured: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            try:
                body = json.loads(raw_body.decode("utf-8"))
            except Exception:
                body = raw_body.decode("utf-8", errors="replace")
            captured.append(
                {
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body,
                }
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"errcode": 0, "ok": true}')

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", captured
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class _LocalSmtpServer:
    """Minimal asyncio SMTP server running in a background thread for EmailSmtpChannel tests."""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self.port: int = 0
        self._ready = threading.Event()
        self._stop_event: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        asyncio.run(self._serve())

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        writer.write(b"220 localhost ESMTP MockServer\r\n")
        await writer.drain()
        mail_from = ""
        rcpt_to: list[str] = []
        in_data = False
        data_lines: list[str] = []

        try:
            while True:
                line_bytes = await reader.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8", errors="replace").rstrip("\r\n")

                if in_data:
                    if line == ".":
                        in_data = False
                        self.messages.append(
                            {
                                "mail_from": mail_from,
                                "rcpt_to": list(rcpt_to),
                                "raw": "\r\n".join(data_lines),
                            }
                        )
                        writer.write(b"250 2.0.0 Ok: queued\r\n")
                        await writer.drain()
                    else:
                        if line.startswith(".."):
                            line = line[1:]
                        data_lines.append(line)
                    continue

                upper = line.upper()
                if upper.startswith(("EHLO", "HELO")):
                    writer.write(b"250-localhost\r\n250 AUTH PLAIN LOGIN\r\n")
                elif upper.startswith("AUTH "):
                    writer.write(b"235 2.7.0 Authentication successful\r\n")
                elif upper.startswith("MAIL FROM:"):
                    mail_from = line.split(":", 1)[1].strip()
                    writer.write(b"250 2.1.0 Ok\r\n")
                elif upper.startswith("RCPT TO:"):
                    rcpt_to.append(line.split(":", 1)[1].strip())
                    writer.write(b"250 2.1.5 Ok\r\n")
                elif upper == "DATA":
                    in_data = True
                    data_lines = []
                    writer.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                elif upper == "QUIT":
                    writer.write(b"221 2.0.0 Bye\r\n")
                    await writer.drain()
                    break
                else:
                    writer.write(b"250 Ok\r\n")
                await writer.drain()
        finally:
            writer.close()

    async def _serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        sock = server.sockets[0]
        self.port = sock.getsockname()[1]
        self._ready.set()
        async with server:
            await self._stop_event.wait()

    def start(self) -> int:
        self._thread.start()
        self._ready.wait(timeout=5)
        return self.port

    def stop(self) -> None:
        if self._loop and self._stop_event:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        self._thread.join(timeout=3)


@pytest.mark.asyncio
async def test_report_dedup_and_empty_report_suppression(
    db_session: AsyncSession,
    api_client: AsyncClient,
) -> None:
    topic = Topic(
        name="Reporting Dedup Topic",
        platform="xiaohongshu",
        keywords_json=["机械键盘"],
        connector_mode="fixture",
        max_notes_per_run=3,
        enabled=True,
    )
    db_session.add(topic)
    await db_session.commit()
    await db_session.refresh(topic)

    await crawl_topic_by_id(db_session, topic.id)

    # First report covers the 3 unreported notes
    rep1 = await generate_report(
        db_session,
        topic_id=topic.id,
        include_already_reported=False,
        allow_extractive_fallback=True,
    )
    assert rep1.note_count == 3

    items = (
        await db_session.execute(select(ReportItem).where(ReportItem.report_id == rep1.id))
    ).scalars().all()
    assert len(items) == 3

    tn_rows = (
        await db_session.execute(select(TopicNote).where(TopicNote.topic_id == topic.id))
    ).scalars().all()
    assert len(tn_rows) == 3
    assert all(tn.last_reported_at is not None for tn in tn_rows)

    # Second report with include_already_reported=False -> suppressed (0 unreported notes)
    with pytest.raises(NoCandidateNotesError):
        await generate_report(
            db_session,
            topic_id=topic.id,
            include_already_reported=False,
            allow_extractive_fallback=True,
        )

    # API endpoint also returns 400 cleanly when 0 unreported notes exist
    api_empty_resp = await api_client.post(
        "/api/v1/reports/generate",
        json={
            "topic_id": topic.id,
            "include_already_reported": False,
            "allow_extractive_fallback": True,
        },
    )
    assert api_empty_resp.status_code == 400

    # With include_already_reported=True -> succeeds and creates a new Report
    rep2_resp = await api_client.post(
        "/api/v1/reports/generate",
        json={
            "topic_id": topic.id,
            "include_already_reported": True,
            "allow_extractive_fallback": True,
        },
    )
    assert rep2_resp.status_code == 201
    assert rep2_resp.json()["note_count"] == 3


@pytest.mark.asyncio
async def test_email_smtp_channel_against_local_mock_smtp_server() -> None:
    smtp_srv = _LocalSmtpServer()
    port = smtp_srv.start()
    try:
        channel = EmailSmtpChannel()
        payload = NotificationPayload(
            report_id=42,
            title="XHS Radar Daily Brief",
            summary_markdown="## Summary\n- [Test Note](https://www.xiaohongshu.com/explore/n1)",
            structured_json={"executive_summary": "Test brief"},
            note_links=[{"title": "Test Note", "url": "https://www.xiaohongshu.com/explore/n1"}],
            created_at=datetime.now(UTC),
        )
        res = await channel.send(
            payload,
            {
                "host": "127.0.0.1",
                "port": port,
                "username": "bot@example.com",
                "password": "synth-smtp-password",
                "from_addr": "radar@example.com",
                "to_addrs": ["team@example.com"],
                "use_tls": False,
            },
            dry_run=False,
        )
        assert res["ok"] is True
        assert res["dry_run"] is False
        assert len(smtp_srv.messages) == 1
        sent = smtp_srv.messages[0]
        assert "radar@example.com" in sent["mail_from"]
        assert "team@example.com" in sent["rcpt_to"][0]
        assert "XHS Radar Daily Brief" in sent["raw"]
        assert "https://www.xiaohongshu.com/explore/n1" in sent["raw"]
    finally:
        smtp_srv.stop()


@pytest.mark.asyncio
async def test_email_smtp_security_resolution_and_dry_run_preview() -> None:
    assert _resolve_smtp_security({"port": 465}) == (465, True, False)
    assert _resolve_smtp_security({"port": 994}) == (994, True, False)
    assert _resolve_smtp_security({"port": 587, "use_ssl": True}) == (587, True, False)
    assert _resolve_smtp_security({"port": 465, "use_ssl": False, "use_tls": True}) == (
        465,
        False,
        True,
    )
    assert _resolve_smtp_security({"port": 587}) == (587, False, True)

    channel = EmailSmtpChannel()
    payload = NotificationPayload(
        report_id=1,
        title="Dry Run SSL",
        summary_markdown="Summary",
        structured_json={},
        note_links=[],
        created_at=datetime.now(UTC),
    )
    res = await channel.send(
        payload,
        {"host": "smtp.163.com", "port": 465, "to_addrs": ["a@example.com"]},
        dry_run=True,
    )
    assert res["ok"] is True
    assert res["preview"]["port"] == 465
    assert res["preview"]["use_ssl"] is True
    assert res["preview"]["use_tls"] is False


@pytest.mark.asyncio
async def test_email_smtp_implicit_ssl_uses_smtp_ssl_with_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}

    class FakeSmtpSsl:
        def __init__(
            self,
            host: str,
            port: int,
            timeout: float,
            context: ssl.SSLContext | None = None,
        ) -> None:
            calls["init"] = {"host": host, "port": port, "timeout": timeout, "context": context}

        def __enter__(self) -> FakeSmtpSsl:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def ehlo(self) -> tuple[int, bytes]:
            calls["ehlo"] = calls.get("ehlo", 0) + 1
            return (250, b"ok")

        def login(self, username: str, password: str) -> None:
            calls["login"] = (username, password)

        def send_message(self, msg: Any) -> None:
            calls["subject"] = msg["Subject"]

    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSmtpSsl)
    channel = EmailSmtpChannel()
    payload = NotificationPayload(
        report_id=9,
        title="Implicit SSL Brief",
        summary_markdown="Body",
        structured_json={},
        note_links=[],
        created_at=datetime.now(UTC),
    )
    res = await channel.send(
        payload,
        {
            "host": "smtp.163.com",
            "port": 465,
            "username": "user@163.com",
            "password": "auth-code",
            "from_addr": "user@163.com",
            "to_addrs": ["dest@example.com"],
        },
        dry_run=False,
    )
    assert res["ok"] is True
    assert calls["init"]["host"] == "smtp.163.com"
    assert calls["init"]["port"] == 465
    assert isinstance(calls["init"]["context"], ssl.SSLContext)
    assert calls["ehlo"] == 1
    assert calls["login"] == ("user@163.com", "auth-code")
    assert calls["subject"] == "Implicit SSL Brief"


@pytest.mark.asyncio
async def test_email_smtp_diagnostic_hints_on_timeout_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class DisconnectedSmtp:
        def __init__(self, **_kwargs: Any) -> None:
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed: timed out")

    monkeypatch.setattr(smtplib, "SMTP", DisconnectedSmtp)
    channel = EmailSmtpChannel()
    payload = NotificationPayload(
        report_id=10,
        title="Timeout Test",
        summary_markdown="Body",
        structured_json={},
        note_links=[],
        created_at=datetime.now(UTC),
    )
    with pytest.raises(RuntimeError) as exc_info:
        await channel.send(
            payload,
            {"host": "smtp.163.com", "port": 587, "to_addrs": ["dest@example.com"]},
            dry_run=False,
        )
    assert "SSL/TLS" in str(exc_info.value)
    assert "465" in str(exc_info.value)

    class HandshakeTimeoutSmtpSsl:
        def __init__(self, **_kwargs: Any) -> None:
            raise TimeoutError("_ssl.c:983: The handshake operation timed out")

    monkeypatch.setattr(smtplib, "SMTP_SSL", HandshakeTimeoutSmtpSsl)
    with pytest.raises(RuntimeError) as ssl_exc_info:
        await channel.send(
            payload,
            {"host": "smtp.163.com", "port": 465, "to_addrs": ["dest@example.com"]},
            dry_run=False,
        )
    assert "TLS 握手超时" in str(ssl_exc_info.value)
    assert "MTU" in str(ssl_exc_info.value)


@pytest.mark.asyncio
async def test_webhook_channel_formats_and_dingtalk_hmac_against_local_http_server(
    db_session: AsyncSession,
    api_client: AsyncClient,
) -> None:
    payload = NotificationPayload(
        report_id=7,
        title="Weekly XHS Digest",
        summary_markdown="### Highlights\n- [Coffee Note](https://www.xiaohongshu.com/explore/c1)",
        structured_json={"executive_summary": "Coffee trends"},
        note_links=[{"title": "Coffee Note", "url": "https://www.xiaohongshu.com/explore/c1"}],
        created_at=datetime.now(UTC),
    )

    with run_mock_http_server() as (base_url, captured):
        adapter = WebhookChannel()

        # 1. Generic
        await adapter.send(
            payload,
            {"url": f"{base_url}/generic", "webhook_format": "generic"},
        )
        # 2. Feishu
        await adapter.send(
            payload,
            {"url": f"{base_url}/feishu", "webhook_format": "feishu"},
        )
        # 3. DingTalk with HMAC secret
        secret = "SEC_synth_dingtalk_secret_987"
        await adapter.send(
            payload,
            {"url": f"{base_url}/dingtalk", "webhook_format": "dingtalk", "secret": secret},
        )
        # 4. WeCom
        await adapter.send(
            payload,
            {"url": f"{base_url}/wecom", "webhook_format": "wecom"},
        )
        # 5. Slack
        await adapter.send(
            payload,
            {"url": f"{base_url}/slack", "webhook_format": "slack"},
        )

        assert len(captured) == 5

        gen_req, feishu_req, ding_req, wecom_req, slack_req = captured
        assert gen_req["body"]["report_id"] == 7
        assert gen_req["body"]["note_links"][0]["url"] == "https://www.xiaohongshu.com/explore/c1"

        assert feishu_req["body"]["msg_type"] == "interactive"
        assert feishu_req["body"]["card"]["header"]["title"]["content"] == "Weekly XHS Digest"

        # Verify DingTalk HMAC-SHA256 query signature
        parsed_url = urllib.parse.urlparse(ding_req["path"])
        qs = urllib.parse.parse_qs(parsed_url.query)
        ts = qs["timestamp"][0]
        recv_sign = qs["sign"][0]
        expected_hmac = hmac.new(
            secret.encode("utf-8"),
            f"{ts}\n{secret}".encode(),
            digestmod=hashlib.sha256,
        ).digest()
        expected_sign = base64.b64encode(expected_hmac).decode("utf-8")
        assert recv_sign == expected_sign
        assert ding_req["body"]["msgtype"] == "markdown"

        assert wecom_req["body"]["msgtype"] == "markdown"
        assert "Weekly XHS Digest" in wecom_req["body"]["markdown"]["content"]

        assert slack_req["body"]["blocks"][0]["type"] == "header"

        # Also test full API report dispatch flow updating dispatch_status + dispatch_log
        topic = Topic(
            name="Webhook Dispatch Topic",
            platform="xiaohongshu",
            keywords_json=["露营"],
            connector_mode="fixture",
            enabled=True,
        )
        ch = NotificationChannel(
            name="Local Generic Webhook",
            channel_type="webhook",
            webhook_format="generic",
            config_json={"url": f"{base_url}/api-dispatch"},
            enabled=True,
        )
        db_session.add_all([topic, ch])
        await db_session.commit()
        await db_session.refresh(topic)
        await db_session.refresh(ch)

        await crawl_topic_by_id(db_session, topic.id)

        gen_resp = await api_client.post(
            "/api/v1/reports/generate",
            json={
                "topic_id": topic.id,
                "channel_ids": [ch.id],
                "dry_run": False,
                "allow_extractive_fallback": True,
            },
        )
        assert gen_resp.status_code == 201
        rep_data = gen_resp.json()
        assert rep_data["dispatch_status"] == "dispatched"
        assert len(rep_data["dispatch_log"]) == 1
        assert rep_data["dispatch_log"][0]["ok"] is True

        # Confirm real HTTP request hit the local mock server
        api_hits = [r for r in captured if r["path"] == "/api-dispatch"]
        assert len(api_hits) == 1
        assert api_hits[0]["body"]["title"] == rep_data["title"]


@pytest.mark.asyncio
async def test_patch_channel_preserves_masked_secrets_and_urls(
    db_session: AsyncSession,
    api_client: AsyncClient,
) -> None:
    # 1. SMTP channel: preserve password when omitted or sent with '****'
    smtp_pw = "real-smtp-secret-9988"
    smtp_resp = await api_client.post(
        "/api/v1/channels",
        json={
            "name": "SMTP Preserve Channel",
            "channel_type": "email_smtp",
            "config_json": {
                "host": "smtp.example.com",
                "port": 587,
                "username": "bot@example.com",
                "password": smtp_pw,
                "from_addr": "bot@example.com",
                "to_addrs": ["team@example.com"],
            },
            "enabled": True,
        },
    )
    assert smtp_resp.status_code == 201
    smtp_id = smtp_resp.json()["id"]

    # Patch omitting password
    p1 = await api_client.patch(
        f"/api/v1/channels/{smtp_id}",
        json={
            "config_json": {
                "host": "smtp2.example.com",
                "port": 465,
                "username": "bot@example.com",
                "from_addr": "bot@example.com",
                "to_addrs": ["team@example.com"],
            }
        },
    )
    assert p1.status_code == 200
    assert smtp_pw not in json.dumps(p1.json())

    # Patch sending masked password ('rea****9988')
    p2 = await api_client.patch(
        f"/api/v1/channels/{smtp_id}",
        json={
            "config_json": {
                "host": "smtp2.example.com",
                "port": 465,
                "username": "bot@example.com",
                "password": p1.json()["config_masked"]["password"],
                "from_addr": "bot@example.com",
                "to_addrs": ["team@example.com"],
            }
        },
    )
    assert p2.status_code == 200

    db_session.expire_all()
    smtp_row = await db_session.get(NotificationChannel, smtp_id)
    assert smtp_row is not None
    assert smtp_row.config_json["password"] == smtp_pw
    assert smtp_row.config_json["host"] == "smtp2.example.com"

    # 2. DingTalk query-token URL + secret preservation
    ding_url = "https://oapi.dingtalk.com/robot/send?access_token=ding_secret_tok_12345"
    ding_secret = "SEC_ding_preserve_67890"
    ding_resp = await api_client.post(
        "/api/v1/channels",
        json={
            "name": "DingTalk Preserve Channel",
            "channel_type": "webhook",
            "webhook_format": "dingtalk",
            "config_json": {"url": ding_url, "secret": ding_secret},
            "enabled": True,
        },
    )
    assert ding_resp.status_code == 201
    ding_data = ding_resp.json()
    ding_id = ding_data["id"]
    assert "****" in ding_data["config_masked"]["url"]
    assert "ding_secret_tok_12345" not in ding_data["config_masked"]["url"]

    patch_ding = await api_client.patch(
        f"/api/v1/channels/{ding_id}",
        json={
            "name": "DingTalk Preserve Renamed",
            "config_json": {
                "url": ding_data["config_masked"]["url"],
                "secret": ding_data["config_masked"]["secret"],
            },
        },
    )
    assert patch_ding.status_code == 200
    db_session.expire_all()
    ding_row = await db_session.get(NotificationChannel, ding_id)
    assert ding_row is not None
    assert ding_row.config_json["url"] == ding_url
    assert ding_row.config_json["secret"] == ding_secret

    # 3. Feishu path-token URL preservation
    feishu_url = "https://open.feishu.cn/open-apis/bot/v2/hook/feishu_secret_path_xyz"
    feishu_resp = await api_client.post(
        "/api/v1/channels",
        json={
            "name": "Feishu Preserve Channel",
            "channel_type": "webhook",
            "webhook_format": "feishu",
            "config_json": {"url": feishu_url},
            "enabled": True,
        },
    )
    assert feishu_resp.status_code == 201
    feishu_data = feishu_resp.json()
    feishu_id = feishu_data["id"]
    assert "feishu_secret_path_xyz" not in feishu_data["config_masked"]["url"]
    assert "/hook/****" in feishu_data["config_masked"]["url"]

    patch_feishu = await api_client.patch(
        f"/api/v1/channels/{feishu_id}",
        json={"config_json": {"url": feishu_data["config_masked"]["url"]}},
    )
    assert patch_feishu.status_code == 200
    db_session.expire_all()
    feishu_row = await db_session.get(NotificationChannel, feishu_id)
    assert feishu_row is not None
    assert feishu_row.config_json["url"] == feishu_url


@pytest.mark.asyncio
async def test_webhook_http_error_redacts_tokens_across_channel_and_report_logs(
    db_session: AsyncSession,
    api_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    query_secret = "secret_query_tok_abc123"
    path_secret = "secret_feishu_hook_xyz789"

    class FailingMockHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"internal webhook error")

        def log_message(self, format: str, *args: Any) -> None:
            return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), FailingMockHandler)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()

    try:
        # Channel with both path secret and query secret in URL
        bad_url = (
            f"http://127.0.0.1:{port}/open-apis/bot/v2/hook/{path_secret}"
            f"?access_token={query_secret}"
        )
        ch_resp = await api_client.post(
            "/api/v1/channels",
            json={
                "name": "Failing Redacted Webhook",
                "channel_type": "webhook",
                "webhook_format": "feishu",
                "config_json": {"url": bad_url},
                "enabled": True,
            },
        )
        assert ch_resp.status_code == 201
        ch_id = ch_resp.json()["id"]

        # 1. Live test endpoint redacts query & path tokens in response and channel.last_error
        test_resp = await api_client.post(
            f"/api/v1/channels/{ch_id}/test",
            json={"dry_run": False},
        )
        assert test_resp.status_code == 200
        test_data = test_resp.json()
        assert test_data["ok"] is False
        assert query_secret not in (test_data["error"] or "")
        assert path_secret not in (test_data["error"] or "")
        assert "****" in (test_data["error"] or "")

        db_session.expire_all()
        ch_row = await db_session.get(NotificationChannel, ch_id)
        assert ch_row is not None
        assert ch_row.last_error is not None
        assert query_secret not in ch_row.last_error
        assert path_secret not in ch_row.last_error

        # 2. Report dispatch redacts tokens in report.dispatch_log & channel.last_error
        topic = Topic(
            name="Redaction Topic",
            platform="xiaohongshu",
            keywords_json=["红茶"],
            connector_mode="fixture",
            enabled=True,
        )
        db_session.add(topic)
        await db_session.commit()
        await db_session.refresh(topic)
        await crawl_topic_by_id(db_session, topic.id)

        gen_resp = await api_client.post(
            "/api/v1/reports/generate",
            json={
                "topic_id": topic.id,
                "channel_ids": [ch_id],
                "dry_run": False,
                "allow_extractive_fallback": True,
            },
        )
        assert gen_resp.status_code == 201
        rep_data = gen_resp.json()
        assert rep_data["dispatch_status"] == "failed"
        log_dump = json.dumps(rep_data["dispatch_log"])
        assert query_secret not in log_dump
        assert path_secret not in log_dump
        assert "****" in log_dump
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=2)


@pytest.mark.asyncio
async def test_multi_keyword_single_crawl_dedup_preserves_all_matched_keywords(
    db_session: AsyncSession,
    api_client: AsyncClient,
) -> None:
    class OverlapKeywordConnector(PlatformConnector):
        platform_name = "xiaohongshu"

        async def verify_auth(self, credential: CredentialContext):  # type: ignore[override]
            raise NotImplementedError

        async def fetch_note_detail(
            self, note_id: str, credential: CredentialContext, xsec_token: str | None = None
        ) -> NormalizedNote | None:
            return None

        async def search_notes(
            self, keyword: str, limit: int, credential: CredentialContext
        ) -> list[NormalizedNote]:
            return [
                NormalizedNote(
                    platform="xiaohongshu",
                    platform_note_id="overlap_kw_note_01",
                    title="Coffee & Espresso Grinder Guide",
                    content="Overlaps across multiple topic keywords.",
                    note_url="https://www.xiaohongshu.com/explore/overlap_kw_note_01",
                    likes=150,
                    collects=60,
                    comments=12,
                    shares=8,
                    matched_keyword=keyword,
                )
            ]

    reg = ConnectorRegistry()
    reg.register(("xiaohongshu", "fixture"), OverlapKeywordConnector)

    topic = Topic(
        name="Multi Keyword Overlap Topic",
        platform="xiaohongshu",
        keywords_json=["手冲咖啡", "磨豆机"],
        connector_mode="fixture",
        max_notes_per_run=5,
        enabled=True,
    )
    db_session.add(topic)
    await db_session.commit()
    await db_session.refresh(topic)

    run, new_notes, updated_notes = await crawl_topic_by_id(
        db_session, topic.id, registry=reg
    )
    assert run.status == "success"
    assert run.notes_fetched == 1
    assert new_notes == 1
    assert updated_notes == 0

    note = (
        await db_session.execute(
            select(Note).where(Note.platform_note_id == "overlap_kw_note_01")
        )
    ).scalar_one()
    assert set(note.matched_keywords_json) == {"手冲咖啡", "磨豆机"}

    tn = (
        await db_session.execute(
            select(TopicNote).where(TopicNote.topic_id == topic.id, TopicNote.note_id == note.id)
        )
    ).scalar_one()
    assert set(tn.matched_keywords_json) == {"手冲咖啡", "磨豆机"}

    api_notes = await api_client.get(f"/api/v1/notes?topic_id={topic.id}")
    assert api_notes.status_code == 200
    assert api_notes.json()["total"] == 1
    assert set(api_notes.json()["items"][0]["matched_keywords"]) == {"手冲咖啡", "磨豆机"}


@pytest.mark.asyncio
async def test_report_beijing_timezone_highlight_only_links_and_html_email(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import email
    import email.policy

    from app.llm.registry import llm_registry
    from app.models.entities import LLMProvider
    from app.notifications.html_renderer import markdown_to_email_html, render_report_email_html
    from app.services.reporting import dispatch_report

    # 1. markdown_to_email_html handles Markdown formatting & blocks XSS
    rendered_md = markdown_to_email_html(
        "# 标题\n\n**加粗** 和 *斜体* 与 `code` 以及 [安全链接](https://www.xiaohongshu.com/explore/1)\n"
        "[恶意](javascript:alert(1)) <script>alert(1)</script>\n\n> 引用提示\n\n- 列表项 A\n"
    )
    assert "<h1" in rendered_md
    assert "<strong" in rendered_md
    assert "<code" in rendered_md
    assert 'href="https://www.xiaohongshu.com/explore/1"' in rendered_md
    assert "javascript:alert" not in rendered_md
    assert "<script>" not in rendered_md
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered_md
    assert "<blockquote" in rendered_md
    assert "<ul" in rendered_md

    # 2. Seed 2 candidate notes, LLM recommends ONLY note_1
    now = datetime.now(UTC)
    n1 = Note(
        platform="xiaohongshu",
        platform_note_id="hl_only_1",
        title="中银香港消费返现 200",
        content="实测有效",
        note_url="https://www.xiaohongshu.com/explore/hl_only_1",
        first_seen_at=now,
        last_seen_at=now,
    )
    n2 = Note(
        platform="xiaohongshu",
        platform_note_id="unrec_2",
        title="陈年老攻略勿看",
        content="水文",
        note_url="https://www.xiaohongshu.com/explore/unrec_2",
        first_seen_at=now,
        last_seen_at=now,
    )
    prov = LLMProvider(
        name="Mock HTML Report LLM",
        provider_type="openai_compat",
        base_url="https://mock.llm.local/v1",
        api_key="sk-synth-html-123",
        model="mock-chat",
        is_active=True,
    )
    db_session.add_all([n1, n2, prov])
    await db_session.commit()

    class SelectiveAdapter:
        provider_type = "openai_compat"
        last_usage = None

        async def complete(self, messages: list[dict[str, Any]], *, json_mode: bool = False) -> str:
            return json.dumps(
                {
                    "executive_summary": "本期仅中银香港返现值得动手。",
                    "key_insights": ["港卡返现门槛较低"],
                    "user_interest_highlights": [
                        {
                            "title": "中银香港消费返现 200",
                            "note_id": "hl_only_1",
                            "note_url": "https://www.xiaohongshu.com/explore/hl_only_1",
                            "why_relevant": "【优惠力度】返现 200 HKD｜【渠道/路径】中银香港 App｜【门槛与截止】月底前｜【时效/避坑】名额充足",
                            "sentiment": "positive",
                            "relevance_score": 0.95,
                        }
                    ],
                    "overall_sentiment": "positive",
                    "recommended_actions": ["打开中银香港 App 报名"],
                },
                ensure_ascii=False,
            )

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(llm_registry, "create", lambda *a, **kw: SelectiveAdapter())

    report = await generate_report(db_session, days=7, allow_extractive_fallback=False)
    assert "北京时间" in report.title
    assert "UTC" not in report.title
    assert "unrec_2" not in report.summary_markdown

    smtp_srv = _LocalSmtpServer()
    port = smtp_srv.start()
    try:
        ch = NotificationChannel(
            name="Local HTML SMTP",
            channel_type="email_smtp",
            config_json={
                "host": "127.0.0.1",
                "port": port,
                "from_addr": "radar@example.com",
                "to_addrs": ["user@example.com"],
                "use_tls": False,
            },
            enabled=True,
        )
        db_session.add(ch)
        await db_session.commit()
        await db_session.refresh(ch)

        results = await dispatch_report(db_session, report, channel_ids=[ch.id], dry_run=False)
        assert results[0]["ok"] is True
        assert results[0]["timestamp"].endswith("+08:00")
        assert results[0]["detail"]["preview"]["note_link_count"] == 1
        assert "北京时间" in results[0]["detail"]["preview"]["date_beijing"]

        assert len(smtp_srv.messages) == 1
        mime_msg = email.message_from_string(
            smtp_srv.messages[0]["raw"], policy=email.policy.default
        )
        assert "+0800" in mime_msg["Date"]
        html_part = mime_msg.get_body(preferencelist=("html",))
        assert html_part is not None
        html_content = html_part.get_content()
        assert "北京时间" in html_content
        assert "优惠力度" in html_content
        assert "https://www.xiaohongshu.com/explore/hl_only_1" in html_content
        assert "https://www.xiaohongshu.com/explore/unrec_2" not in html_content
        assert "Note Links" not in html_content
        assert "## 执行摘要" not in html_content
    finally:
        smtp_srv.stop()

    # 3. Zero-highlight payload renders clean empty state
    empty_html = render_report_email_html(
        NotificationPayload(
            report_id=99,
            title="全主题综合简报 · 2026-12-07 13:00 (北京时间)",
            summary_markdown="## 执行摘要\n【本期无高价值新羊毛】",
            structured_json={
                "executive_summary": "【本期无高价值新羊毛】",
                "key_insights": [],
                "user_interest_highlights": [],
                "overall_sentiment": "neutral",
                "recommended_actions": [],
            },
            note_links=[],
            created_at=datetime(2026, 12, 7, 5, 0, tzinfo=UTC),
        )
    )
    assert "2026-12-07 13:00 (北京时间)" in empty_html
    assert "本期筛选后暂无值得重点推荐的笔记" in empty_html
