"""Gate 2 Challenger empirical probes and regression tests.

Covers:
1. Concurrency & race probes (same-topic lock, multi-topic SQLite lock contention, shared-note upsert race).
2. Boundary & adversarial inputs (curl_parser, trends, scheduler, llm/reporting, notifications).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import urllib.parse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db_module
from app.config import reset_settings_cache
from app.connectors.base import CredentialContext, NormalizedNote, PlatformConnector
from app.connectors.registry import ConnectorRegistry
from app.llm.base import LLMError, LLMProviderAdapter
from app.llm.summarizer import TopicSummarizer, extract_json_payload
from app.main import create_app
from app.models.entities import (
    CrawlRun,
    Note,
    NoteSnapshot,
    NotificationChannel,
    Report,
    Topic,
    TopicNote,
)
from app.notifications.webhook import sign_dingtalk_url
from app.services.crawler import crawl_topic_by_id
from app.services.curl_parser import parse_curl_or_cookie
from app.services.dedup import upsert_notes_for_topic
from app.services.reporting import generate_report
from app.services.scheduler import scheduler_service
from app.services.trends import compute_heat_score

# ---------------------------------------------------------------------------
# 1. Concurrency & Race Probes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_same_topic_concurrent_crawls_serialized_without_duplicates(
    db_session: AsyncSession,
    _isolate_env: Path,
) -> None:
    """Simultaneous crawl_topic_by_id() calls on the same topic_id serialize cleanly via per-topic lock."""
    topic = Topic(
        name="Concurrent Same Topic",
        platform="xiaohongshu",
        keywords_json=["手冲咖啡"],
        connector_mode="fixture",
        max_notes_per_run=4,
        enabled=True,
    )
    db_session.add(topic)
    await db_session.commit()
    await db_session.refresh(topic)
    topic_id = topic.id

    async def run_isolated() -> tuple[CrawlRun, int, int]:
        async with db_module.AsyncSessionLocal() as sess:
            return await crawl_topic_by_id(sess, topic_id)

    results = await asyncio.gather(run_isolated(), run_isolated(), run_isolated())
    assert all(run.status == "success" for run, _, _ in results)

    async with db_module.AsyncSessionLocal() as check_sess:
        notes_count = (await check_sess.execute(select(func.count(Note.id)))).scalar_one()
        tn_count = (
            await check_sess.execute(
                select(func.count(TopicNote.id)).where(TopicNote.topic_id == topic_id)
            )
        ).scalar_one()
        snaps_count = (await check_sess.execute(select(func.count(NoteSnapshot.id)))).scalar_one()
        runs_count = (
            await check_sess.execute(
                select(func.count(CrawlRun.id)).where(CrawlRun.topic_id == topic_id)
            )
        ).scalar_one()

    assert notes_count == 4
    assert tn_count == 4
    assert snaps_count == 12
    assert runs_count == 3


@pytest.mark.asyncio
async def test_concurrent_multi_topic_crawl_does_not_hold_sqlite_lock_across_network_io(
    _isolate_env: Path,
) -> None:
    """Regression: crawler must not hold SQLite write transaction open during slow HTTP calls (>5s busy_timeout)."""
    await db_module.configure_database(f"sqlite+aiosqlite:///{_isolate_env}")
    await db_module.init_db()

    try:
        class SlowHttpConnector(PlatformConnector):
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
                # Simulate realistic live HTTP search + detail pagination > SQLite busy_timeout=5000ms
                await asyncio.sleep(5.3)
                return [
                    NormalizedNote(
                        platform="xiaohongshu",
                        platform_note_id=f"slow_http_{keyword}",
                        title=f"Slow Note {keyword}",
                        content="Body",
                        note_url=f"https://www.xiaohongshu.com/explore/slow_http_{keyword}",
                        likes=50,
                        collects=10,
                        comments=5,
                        shares=1,
                        matched_keyword=keyword,
                    )
                ]

        reg = ConnectorRegistry()
        reg.register(("xiaohongshu", "fixture"), SlowHttpConnector)

        async with db_module.AsyncSessionLocal() as sess:
            t1 = Topic(
                name="Slow Multi A",
                platform="xiaohongshu",
                keywords_json=["alpha"],
                connector_mode="fixture",
                enabled=True,
            )
            t2 = Topic(
                name="Slow Multi B",
                platform="xiaohongshu",
                keywords_json=["beta"],
                connector_mode="fixture",
                enabled=True,
            )
            sess.add_all([t1, t2])
            await sess.commit()
            await sess.refresh(t1)
            await sess.refresh(t2)
            t1_id, t2_id = t1.id, t2.id

        async def run_topic(tid: int) -> tuple[CrawlRun, int, int]:
            async with db_module.AsyncSessionLocal() as sess:
                return await crawl_topic_by_id(sess, tid, registry=reg)

        res1, res2 = await asyncio.gather(run_topic(t1_id), run_topic(t2_id))
        assert res1[0].status == "success"
        assert res2[0].status == "success"
    finally:
        await db_module.async_engine.dispose()


@pytest.mark.asyncio
async def test_concurrent_multi_topic_upsert_same_note_no_integrity_error(
    _isolate_env: Path,
) -> None:
    """Regression: concurrent multi-topic ingestion of the same (platform, platform_note_id) must not raise IntegrityError."""
    await db_module.configure_database(f"sqlite+aiosqlite:///{_isolate_env}")
    await db_module.init_db()

    try:
        async with db_module.AsyncSessionLocal() as sess:
            t1 = Topic(
                name="Overlap Race A",
                platform="xiaohongshu",
                keywords_json=["kwA"],
                connector_mode="fixture",
                enabled=True,
            )
            t2 = Topic(
                name="Overlap Race B",
                platform="xiaohongshu",
                keywords_json=["kwB"],
                connector_mode="fixture",
                enabled=True,
            )
            sess.add_all([t1, t2])
            await sess.flush()
            r1 = CrawlRun(
                topic_id=t1.id,
                platform="xiaohongshu",
                trigger_type="manual",
                status="running",
                started_at=datetime.now(UTC),
            )
            r2 = CrawlRun(
                topic_id=t2.id,
                platform="xiaohongshu",
                trigger_type="manual",
                status="running",
                started_at=datetime.now(UTC),
            )
            sess.add_all([r1, r2])
            await sess.commit()
            t1_id, t2_id, r1_id, r2_id = t1.id, t2.id, r1.id, r2.id

        notes_a = [
            NormalizedNote(
                platform="xiaohongshu",
                platform_note_id=f"shared_race_{i}",
                title=f"Shared {i}",
                content="Content",
                note_url=f"https://www.xiaohongshu.com/explore/shared_race_{i}",
                likes=100 + i,
                collects=20,
                comments=5,
                shares=2,
                matched_keyword="kwA",
            )
            for i in range(10)
        ]
        notes_b = [
            NormalizedNote(
                platform="xiaohongshu",
                platform_note_id=f"shared_race_{i}",
                title=f"Shared {i}",
                content="Content",
                note_url=f"https://www.xiaohongshu.com/explore/shared_race_{i}",
                likes=110 + i,
                collects=22,
                comments=6,
                shares=3,
                matched_keyword="kwB",
            )
            for i in range(10)
        ]

        async def worker(tid: int, rid: int, batch: list[NormalizedNote]) -> tuple[int, int]:
            async with db_module.AsyncSessionLocal() as sess:
                topic = await sess.get(Topic, tid)
                run = await sess.get(CrawlRun, rid)
                assert topic is not None and run is not None
                res = await upsert_notes_for_topic(
                    sess, topic=topic, crawl_run=run, normalized_notes=batch
                )
                await sess.commit()
                return res

        await asyncio.gather(worker(t1_id, r1_id, notes_a), worker(t2_id, r2_id, notes_b))

        async with db_module.AsyncSessionLocal() as check_sess:
            total_notes = (await check_sess.execute(select(func.count(Note.id)))).scalar_one()
            total_tn = (await check_sess.execute(select(func.count(TopicNote.id)))).scalar_one()
            assert total_notes == 10
            assert total_tn == 20
    finally:
        await db_module.async_engine.dispose()


# ---------------------------------------------------------------------------
# 2. Boundary & Adversarial Input Probes
# ---------------------------------------------------------------------------


def test_curl_parser_boundary_cases_ansi_c_multiline_and_cookies() -> None:
    """Test multiline continuations, missing cookies, duplicate cookie keys, transient stripping, storageState."""
    # Simple ANSI-C quoting + CRLF multiline continuation + duplicate cookie keys + transient stripping
    simple_ansi = (
        "curl $'https://edith.xiaohongshu.com/api/sns/web/v1/search/notes' \\\r\n"
        "  -H $'cookie: a1=first_a1; web_session=ws_1; a1=final_a1' \\\r\n"
        "  -H $'user-agent: Mozilla/5.0 Test' \\\r\n"
        "  -H $'x-s: stale_xs' \\\r\n"
        "  -H $'x-s-common: stale_xsc' \\\r\n"
        "  -H $'x-t: 1700000000' \\\r\n"
        "  -H $'x-rap-param: stale_rap'"
    )
    parsed_simple = parse_curl_or_cookie(raw_input=simple_ansi)
    assert parsed_simple.detected_auth_type == "curl"
    assert parsed_simple.cookie_str == "a1=final_a1; web_session=ws_1"
    assert parsed_simple.headers == {"user-agent": "Mozilla/5.0 Test"}

    # Missing cookies in curl
    no_cookie_curl = (
        "curl 'https://edith.xiaohongshu.com/api' \\\n"
        "  -H 'origin: https://www.xiaohongshu.com'"
    )
    parsed_no_cookie = parse_curl_or_cookie(raw_input=no_cookie_curl)
    assert parsed_no_cookie.cookie_str == ""
    assert parsed_no_cookie.headers == {"origin": "https://www.xiaohongshu.com"}

    # Playwright storageState JSON
    storage = json.dumps(
        {
            "cookies": [
                {"name": "a1", "value": "v1"},
                {"name": "a1", "value": "v2"},
                {"name": "web_session", "value": "ws_pw"},
            ],
            "origins": [],
        }
    )
    parsed_pw = parse_curl_or_cookie(raw_input=storage)
    assert parsed_pw.detected_auth_type == "playwright_storage"
    assert parsed_pw.cookie_str == "a1=v2; web_session=ws_pw"


def test_curl_parser_ansi_c_quoting_with_escaped_quotes_and_escapes() -> None:
    """Regression: ANSI-C $'...' strings containing \\' or \\x20 must decode cleanly instead of losing cookies/headers."""
    cmd = (
        "curl $'https://edith.xiaohongshu.com/api/sns/web/v1/feed' \\\r\n"
        "  -H $'cookie: a1=abc123; custom=val\\'quoted; web_session=ws999' \\\r\n"
        "  -H $'user-agent: Mozilla/5.0\\x20Custom' \\\r\n"
        "  -H $'x-s: drop_me' \\\r\n"
        "  -H $'x-rap-param: drop_me_too'"
    )
    parsed = parse_curl_or_cookie(raw_input=cmd)
    assert parsed.detected_auth_type == "curl"
    assert "a1=abc123" in parsed.cookie_str
    assert "web_session=ws999" in parsed.cookie_str
    assert parsed.headers.get("user-agent") == "Mozilla/5.0 Custom"
    assert "x-s" not in parsed.headers
    assert "x-rap-param" not in parsed.headers


@pytest.mark.asyncio
async def test_trends_boundary_cases_zero_future_none_negative_delta_and_empty_db(
    db_session: AsyncSession,
    api_client: AsyncClient,
) -> None:
    """Test 0 engagement, published_at=None, future published_at (>now), negative/zero delta, and empty DB trends."""
    # Empty DB GET /api/v1/trends
    empty_resp = await api_client.get("/api/v1/trends")
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {
        "series": [],
        "keyword_breakdown": [],
        "rising_notes": [],
        "summary_metrics": {
            "total_notes": 0,
            "avg_heat_score": 0.0,
            "top_heat_score": 0.0,
            "avg_heat_delta": 0.0,
        },
    }

    ref = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    assert compute_heat_score(likes=0, collects=0, comments=0, shares=0, reference_time=ref) == 0.0
    assert (
        compute_heat_score(
            likes=10, collects=0, comments=0, shares=0, published_at=None, reference_time=ref
        )
        == 10.0
    )
    # Future published_at (> now) clamps age_hours to 1.0, matching 1h ago
    future_score = compute_heat_score(
        likes=10,
        collects=0,
        comments=0,
        shares=0,
        published_at=ref + timedelta(hours=48),
        reference_time=ref,
    )
    one_hour_score = compute_heat_score(
        likes=10,
        collects=0,
        comments=0,
        shares=0,
        published_at=ref - timedelta(hours=1),
        reference_time=ref,
    )
    assert future_score == one_hour_score

    # Negative & zero heat_delta on repeated upsert
    topic = Topic(
        name="Delta Boundary Topic",
        platform="xiaohongshu",
        keywords_json=["delta"],
        connector_mode="fixture",
        enabled=True,
    )
    db_session.add(topic)
    await db_session.flush()
    run = CrawlRun(
        topic_id=topic.id,
        platform="xiaohongshu",
        trigger_type="manual",
        status="success",
        started_at=ref,
    )
    db_session.add(run)
    await db_session.flush()

    def _note(likes: int) -> NormalizedNote:
        return NormalizedNote(
            platform="xiaohongshu",
            platform_note_id="delta_001",
            title="Delta Note",
            content="Body",
            note_url="https://www.xiaohongshu.com/explore/delta_001",
            likes=likes,
            collects=0,
            comments=0,
            shares=0,
            matched_keyword="delta",
        )

    await upsert_notes_for_topic(
        db_session, topic=topic, crawl_run=run, normalized_notes=[_note(100)], captured_at=ref
    )
    await upsert_notes_for_topic(
        db_session,
        topic=topic,
        crawl_run=run,
        normalized_notes=[_note(70)],
        captured_at=ref + timedelta(minutes=5),
    )
    note_row = (
        await db_session.execute(select(Note).where(Note.platform_note_id == "delta_001"))
    ).scalar_one()
    assert note_row.heat_delta == -30.0

    await upsert_notes_for_topic(
        db_session,
        topic=topic,
        crawl_run=run,
        normalized_notes=[_note(70)],
        captured_at=ref + timedelta(minutes=10),
    )
    await db_session.refresh(note_row)
    assert note_row.heat_delta == 0.0


@pytest.mark.asyncio
async def test_empty_query_params_coerced_to_none_across_list_endpoints(
    api_client: AsyncClient,
) -> None:
    """Regression: OptionalQueryInt/Bool/Float fields should coerce empty string query params to None (200 OK, not 422)."""
    for endpoint in (
        "/api/v1/trends?topic_id=&days=14&bucket=day",
        "/api/v1/notes?topic_id=&reported=&min_heat=",
        "/api/v1/reports?topic_id=",
        "/api/v1/runs?topic_id=",
    ):
        resp = await api_client.get(endpoint)
        assert resp.status_code == 200, f"Expected 200 for {endpoint}, got {resp.status_code}: {resp.text}"


@pytest.mark.asyncio
async def test_scheduler_disabled_topic_job_removal_and_empty_report_suppression(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify scheduler removes jobs on disable and suppresses empty reports when 0 unreported notes exist."""
    db_file = tmp_path / "sched_probe.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("ENABLE_SCHEDULER", "true")
    reset_settings_cache()

    await db_module.configure_database(f"sqlite+aiosqlite:///{db_file}")
    await db_module.init_db()
    await scheduler_service.start()
    try:
        app = create_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            create_resp = await client.post(
                "/api/v1/topics",
                json={
                    "name": "Scheduler Lifecycle Topic",
                    "keywords": ["AI"],
                    "connector_mode": "fixture",
                    "schedule_cron": "0 */6 * * *",
                    "report_schedule_cron": "0 9 * * *",
                    "enabled": True,
                },
            )
            assert create_resp.status_code == 201
            tid = create_resp.json()["id"]
            assert scheduler_service._scheduler is not None
            assert scheduler_service._scheduler.get_job(f"crawl_topic_{tid}") is not None
            assert scheduler_service._scheduler.get_job(f"report_topic_{tid}") is not None

            # Disable topic -> both crawl and report jobs must be removed
            patch_resp = await client.patch(f"/api/v1/topics/{tid}", json={"enabled": False})
            assert patch_resp.status_code == 200
            assert patch_resp.json()["next_run_at"] is None
            assert scheduler_service._scheduler.get_job(f"crawl_topic_{tid}") is None
            assert scheduler_service._scheduler.get_job(f"report_topic_{tid}") is None

            # Running scheduled report with 0 unreported notes suppresses Report creation
            await scheduler_service._run_scheduled_report(tid)
            async with db_module.AsyncSessionLocal() as sess:
                rep_count = (await sess.execute(select(func.count(Report.id)))).scalar_one()
                assert rep_count == 0
    finally:
        await scheduler_service.shutdown()
        await db_module.async_engine.dispose()


@pytest.mark.asyncio
async def test_topic_invalid_cron_rejected_even_when_scheduler_disabled_and_never_500s(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: invalid schedule_cron / report_schedule_cron must return 422 on POST/PATCH regardless of ENABLE_SCHEDULER."""
    db_file = tmp_path / "cron_validation.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    reset_settings_cache()

    await db_module.configure_database(f"sqlite+aiosqlite:///{db_file}")
    await db_module.init_db()
    try:
        app = create_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            bad_post = await client.post(
                "/api/v1/topics",
                json={
                    "name": "Invalid Cron Topic",
                    "keywords": ["coffee"],
                    "schedule_cron": "not a valid cron",
                },
            )
            assert bad_post.status_code == 422, f"Expected 422, got {bad_post.status_code}: {bad_post.text}"

            good_post = await client.post(
                "/api/v1/topics",
                json={
                    "name": "Valid Cron Topic",
                    "keywords": ["coffee"],
                    "schedule_cron": "0 */6 * * *",
                },
            )
            assert good_post.status_code == 201
            tid = good_post.json()["id"]

            bad_patch = await client.patch(
                f"/api/v1/topics/{tid}",
                json={"schedule_cron": "99 99 * * *"},
            )
            assert bad_patch.status_code == 422, f"Expected 422, got {bad_patch.status_code}: {bad_patch.text}"
    finally:
        await db_module.async_engine.dispose()


@pytest.mark.asyncio
async def test_llm_fenced_partial_json_and_missing_provider_and_reporting_flags(
    db_session: AsyncSession,
    api_client: AsyncClient,
) -> None:
    """Verify fenced ```json``` parsing, partial JSON repair, missing provider error, and include_already_reported toggle."""
    fenced_raw = (
        "Analysis complete:\n```json\n"
        '{"executive_summary": "Fenced summary", '
        '"user_interest_highlights": [{"note_id": "n_1", "sentiment": "INVALID", "relevance_score": 4.2}]}'
        "\n```\nThank you."
    )
    parsed = extract_json_payload(fenced_raw)
    assert parsed["executive_summary"] == "Fenced summary"

    class FencedPartialAdapter(LLMProviderAdapter):
        provider_type = "openai_compat"

        async def complete(self, messages: list[dict[str, str]], *, json_mode: bool = False) -> str:
            return fenced_raw

        async def health_check(self) -> dict[str, Any]:
            return {"ok": True}

    note = Note(
        platform="xiaohongshu",
        platform_note_id="n_1",
        title="Sample Note",
        content="Body",
        note_url="https://www.xiaohongshu.com/explore/n_1",
        latest_likes=10,
        latest_collects=5,
        latest_comments=1,
        latest_shares=0,
        latest_heat_score=23.0,
        heat_delta=0.0,
        first_seen_at=datetime.now(UTC),
        last_seen_at=datetime.now(UTC),
    )
    summarizer = TopicSummarizer()
    summary, md = await summarizer.summarize("Test Topic", [note], FencedPartialAdapter())
    assert summary.executive_summary == "Fenced summary"
    assert summary.key_insights == []
    assert summary.overall_sentiment == "neutral"
    assert summary.user_interest_highlights[0]["sentiment"] == "neutral"
    assert summary.user_interest_highlights[0]["relevance_score"] == 1.0
    assert summary.user_interest_highlights[0]["note_url"] == "https://www.xiaohongshu.com/explore/n_1"
    assert "[Sample Note](https://www.xiaohongshu.com/explore/n_1)" in md

    # Missing active provider -> LLMError / HTTP 400 when allow_extractive_fallback=False
    with pytest.raises(LLMError, match="No active LLM provider"):
        await summarizer.summarize("Test Topic", [note], None, allow_extractive_fallback=False)

    topic = Topic(
        name="Missing LLM Reporting Topic",
        platform="xiaohongshu",
        keywords_json=["手冲咖啡"],
        connector_mode="fixture",
        max_notes_per_run=2,
        enabled=True,
    )
    db_session.add(topic)
    await db_session.commit()
    await db_session.refresh(topic)
    await crawl_topic_by_id(db_session, topic.id)

    missing_llm_resp = await api_client.post(
        "/api/v1/reports/generate",
        json={"topic_id": topic.id, "allow_extractive_fallback": False},
    )
    assert missing_llm_resp.status_code == 400
    assert "No active LLM provider" in missing_llm_resp.json()["detail"]

    # Generate first report with extractive fallback, then test include_already_reported=False vs True
    first_rep = await api_client.post(
        "/api/v1/reports/generate",
        json={"topic_id": topic.id, "include_already_reported": False, "allow_extractive_fallback": True},
    )
    assert first_rep.status_code == 201
    assert first_rep.json()["note_count"] == 2

    second_suppressed = await api_client.post(
        "/api/v1/reports/generate",
        json={"topic_id": topic.id, "include_already_reported": False, "allow_extractive_fallback": True},
    )
    assert second_suppressed.status_code == 400

    second_included = await api_client.post(
        "/api/v1/reports/generate",
        json={"topic_id": topic.id, "include_already_reported": True, "allow_extractive_fallback": True},
    )
    assert second_included.status_code == 201
    assert second_included.json()["note_count"] == 2


@pytest.mark.asyncio
async def test_notifications_dingtalk_signature_math_and_smtp_connection_refused_logging(
    db_session: AsyncSession,
) -> None:
    """Verify DingTalk HMAC-SHA256 math and graceful dispatch_log failure recording on SMTP connection refused."""
    secret = "SEC_math_verify_secret_123"
    for base in (
        "https://oapi.dingtalk.com/robot/send?access_token=abc",
        "https://example.com/ding",
    ):
        signed = sign_dingtalk_url(base, secret)
        parsed = urllib.parse.urlparse(signed)
        qs = urllib.parse.parse_qs(parsed.query)
        ts = qs["timestamp"][0]
        recv_sign = qs["sign"][0]
        expected_digest = hmac.new(
            secret.encode("utf-8"),
            f"{ts}\n{secret}".encode(),
            digestmod=hashlib.sha256,
        ).digest()
        expected_sign = base64.b64encode(expected_digest).decode("utf-8")
        assert recv_sign == expected_sign

    topic = Topic(
        name="SMTP Failure Log Topic",
        platform="xiaohongshu",
        keywords_json=["test"],
        connector_mode="fixture",
        max_notes_per_run=1,
        enabled=True,
    )
    ch = NotificationChannel(
        name="Unreachable SMTP",
        channel_type="email_smtp",
        config_json={
            "host": "127.0.0.1",
            "port": 1,
            "to_addrs": ["ops@example.com"],
            "use_tls": False,
            "timeout": 1.0,
        },
        enabled=True,
    )
    db_session.add_all([topic, ch])
    await db_session.commit()
    await db_session.refresh(topic)
    await db_session.refresh(ch)

    await crawl_topic_by_id(db_session, topic.id)
    report = await generate_report(
        db_session,
        topic_id=topic.id,
        channel_ids=[ch.id],
        dry_run=False,
        allow_extractive_fallback=True,
    )
    await db_session.refresh(ch)

    assert report.dispatch_status == "failed"
    assert len(report.dispatch_log_json) == 1
    log_entry = report.dispatch_log_json[0]
    assert log_entry["ok"] is False
    assert log_entry["channel_id"] == ch.id
    assert log_entry.get("error")
    assert ch.last_error == log_entry["error"]
