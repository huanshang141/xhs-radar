"""Tests for note deduplication, heat_score/heat_delta, cross-topic topic_notes, and trends API."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base import CredentialContext, NormalizedNote, PlatformConnector
from app.connectors.registry import ConnectorRegistry
from app.models.entities import CrawlRun, Note, NoteSnapshot, Topic, TopicNote
from app.services.crawler import crawl_topic_by_id
from app.services.dedup import upsert_notes_for_topic
from app.services.reporting import generate_report
from app.services.trends import compute_heat_score


def test_compute_heat_score_weighted_and_recency_decay() -> None:
    ref = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    # Without published_at -> recency_factor = 1.0
    score_no_pub = compute_heat_score(
        likes=100, collects=50, comments=20, shares=10, published_at=None, reference_time=ref
    )
    # 1*100 + 2*50 + 3*20 + 4*10 = 100 + 100 + 60 + 40 = 300.0
    assert score_no_pub == 300.0

    fresh_pub = ref - timedelta(hours=1)
    old_pub = ref - timedelta(hours=240)
    score_fresh = compute_heat_score(
        likes=100, collects=50, comments=20, shares=10, published_at=fresh_pub, reference_time=ref
    )
    score_old = compute_heat_score(
        likes=100, collects=50, comments=20, shares=10, published_at=old_pub, reference_time=ref
    )
    assert score_fresh > score_old > 0.0
    assert score_fresh < score_no_pub


@pytest.mark.asyncio
async def test_repeated_crawl_deduplicates_notes_and_appends_snapshots(
    db_session: AsyncSession,
) -> None:
    topic = Topic(
        name="Coffee Gear",
        platform="xiaohongshu",
        keywords_json=["手冲咖啡"],
        connector_mode="fixture",
        max_notes_per_run=3,
        enabled=True,
    )
    db_session.add(topic)
    await db_session.commit()
    await db_session.refresh(topic)

    run1, new1, upd1 = await crawl_topic_by_id(db_session, topic.id)
    assert run1.status == "success"
    assert new1 == 3
    assert upd1 == 0

    total_notes_after_1 = (await db_session.execute(select(func.count(Note.id)))).scalar_one()
    total_snaps_after_1 = (await db_session.execute(select(func.count(NoteSnapshot.id)))).scalar_one()
    assert total_notes_after_1 == 3
    assert total_snaps_after_1 == 3

    # Second run via default_connector_registry creates a new MockXiaohongshuConnector,
    # so let's also test increasing metrics via a stateful connector to verify positive heat_delta
    class GrowingConnector(PlatformConnector):
        platform_name = "xiaohongshu"

        def __init__(self) -> None:
            self.step = 0

        async def verify_auth(self, credential: CredentialContext):  # type: ignore[override]
            raise NotImplementedError

        async def fetch_note_detail(self, note_id: str, credential: CredentialContext, xsec_token: str | None = None):
            return None

        async def search_notes(
            self, keyword: str, limit: int, credential: CredentialContext
        ) -> list[NormalizedNote]:
            self.step += 1
            return [
                NormalizedNote(
                    platform="xiaohongshu",
                    platform_note_id="dedup_note_001",
                    title="Coffee Dripper Benchmark",
                    content="Full comparison.",
                    note_url="https://www.xiaohongshu.com/explore/dedup_note_001",
                    likes=100 + self.step * 50,
                    collects=40 + self.step * 20,
                    comments=10 + self.step * 5,
                    shares=5 + self.step * 2,
                    matched_keyword=keyword,
                )
            ]

    reg = ConnectorRegistry()
    growing = GrowingConnector()
    reg.register(("xiaohongshu", "fixture"), lambda: growing)

    r_a, n_a, u_a = await crawl_topic_by_id(db_session, topic.id, registry=reg)
    assert n_a == 1 and u_a == 0
    r_b, n_b, u_b = await crawl_topic_by_id(db_session, topic.id, registry=reg)
    assert n_b == 0 and u_b == 1
    assert r_b.id != r_a.id

    note = (
        await db_session.execute(
            select(Note).where(Note.platform_note_id == "dedup_note_001")
        )
    ).scalar_one()
    assert note.latest_likes == 200
    assert note.heat_delta > 0

    snaps = (
        await db_session.execute(
            select(NoteSnapshot)
            .where(NoteSnapshot.note_id == note.id)
            .order_by(NoteSnapshot.captured_at.asc(), NoteSnapshot.id.asc())
        )
    ).scalars().all()
    assert len(snaps) == 2
    assert snaps[1].likes > snaps[0].likes
    assert round(snaps[1].heat_score - snaps[0].heat_score, 2) == note.heat_delta


@pytest.mark.asyncio
async def test_cross_topic_association_and_independent_report_dedup(
    api_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Two topics matching the same note share one Note row; reporting Topic A does NOT suppress Topic B."""
    t_a = Topic(
        name="Topic A",
        platform="xiaohongshu",
        keywords_json=["keywordA"],
        connector_mode="fixture",
        enabled=True,
    )
    t_b = Topic(
        name="Topic B",
        platform="xiaohongshu",
        keywords_json=["keywordB"],
        connector_mode="fixture",
        enabled=True,
    )
    db_session.add_all([t_a, t_b])
    await db_session.flush()

    shared_note_a = NormalizedNote(
        platform="xiaohongshu",
        platform_note_id="shared_xhs_999",
        title="Cross-topic Viral Note",
        content="Appears in both Topic A and Topic B searches.",
        note_url="https://www.xiaohongshu.com/explore/shared_xhs_999",
        likes=300,
        collects=120,
        comments=30,
        shares=20,
        matched_keyword="keywordA",
    )
    shared_note_b = NormalizedNote(
        platform="xiaohongshu",
        platform_note_id="shared_xhs_999",
        title="Cross-topic Viral Note",
        content="Appears in both Topic A and Topic B searches.",
        note_url="https://www.xiaohongshu.com/explore/shared_xhs_999",
        likes=320,
        collects=130,
        comments=32,
        shares=22,
        matched_keyword="keywordB",
    )

    now = datetime.now(UTC)
    run_a = CrawlRun(topic_id=t_a.id, platform="xiaohongshu", trigger_type="manual", status="success", started_at=now)
    run_b = CrawlRun(topic_id=t_b.id, platform="xiaohongshu", trigger_type="manual", status="success", started_at=now)
    db_session.add_all([run_a, run_b])
    await db_session.flush()

    await upsert_notes_for_topic(db_session, topic=t_a, crawl_run=run_a, normalized_notes=[shared_note_a], captured_at=now)
    await upsert_notes_for_topic(db_session, topic=t_b, crawl_run=run_b, normalized_notes=[shared_note_b], captured_at=now + timedelta(minutes=5))
    await db_session.commit()

    # Only ONE canonical Note row exists
    note_rows = (await db_session.execute(select(Note).where(Note.platform_note_id == "shared_xhs_999"))).scalars().all()
    assert len(note_rows) == 1
    assert set(note_rows[0].matched_keywords_json) == {"keywordA", "keywordB"}

    # Both topics see the note via GET /api/v1/notes?topic_id=
    res_a = await api_client.get(f"/api/v1/notes?topic_id={t_a.id}")
    res_b = await api_client.get(f"/api/v1/notes?topic_id={t_b.id}")
    assert res_a.status_code == 200 and res_a.json()["total"] == 1
    assert res_b.status_code == 200 and res_b.json()["total"] == 1
    assert set(res_a.json()["items"][0]["topic_ids"]) == {t_a.id,reconnect_b := t_b.id}
    assert reconnect_b == t_b.id

    # Report Topic A -> suppresses further unreported queries for Topic A, NOT Topic B
    rep_a = await generate_report(db_session, topic_id=t_a.id, allow_extractive_fallback=True)
    assert rep_a.note_count == 1

    # Topic A unreported is now 0, Topic B unreported is still 1
    unrep_a = await api_client.get(f"/api/v1/notes?topic_id={t_a.id}&reported=false")
    unrep_b = await api_client.get(f"/api/v1/notes?topic_id={t_b.id}&reported=false")
    assert unrep_a.json()["total"] == 0
    assert unrep_b.json()["total"] == 1

    rep_b = await generate_report(db_session, topic_id=t_b.id, allow_extractive_fallback=True)
    assert rep_b.note_count == 1

    # Verify TopicNote rows track last_reported_at independently
    tn_rows = (await db_session.execute(select(TopicNote))).scalars().all()
    assert len(tn_rows) == 2
    assert all(tn.last_reported_at is not None for tn in tn_rows)


@pytest.mark.asyncio
async def test_trends_endpoint_bucket_aggregation_and_rising_notes(
    api_client: AsyncClient,
) -> None:
    create_resp = await api_client.post(
        "/api/v1/topics",
        json={
            "name": "Trend Analytics Topic",
            "platform": "xiaohongshu",
            "keywords": ["AI工具", "效率神器"],
            "connector_mode": "fixture",
            "max_notes_per_run": 4,
        },
    )
    assert create_resp.status_code == 201
    topic_id = create_resp.json()["id"]

    # Run twice so notes have snapshots
    r1 = await api_client.post(f"/api/v1/topics/{topic_id}/run")
    r2 = await api_client.post(f"/api/v1/topics/{topic_id}/run")
    assert r1.status_code == 200 and r2.status_code == 200

    day_trends = await api_client.get(f"/api/v1/trends?topic_id={topic_id}&days=14&bucket=day")
    assert day_trends.status_code == 200
    body = day_trends.json()
    assert len(body["series"]) >= 1
    assert body["series"][0]["snapshot_count"] >= 4
    assert body["series"][0]["total_engagement"] > 0
    assert len(body["keyword_breakdown"]) >= 1
    assert len(body["rising_notes"]) >= 1
    assert body["summary_metrics"]["total_notes"] >= 1
    assert body["summary_metrics"]["top_heat_score"] >= body["summary_metrics"]["avg_heat_score"]

    hour_trends = await api_client.get(f"/api/v1/trends?topic_id={topic_id}&days=7&bucket=hour")
    assert hour_trends.status_code == 200
    assert len(hour_trends.json()["series"]) >= 1
    assert ":" in hour_trends.json()["series"][0]["bucket"]
