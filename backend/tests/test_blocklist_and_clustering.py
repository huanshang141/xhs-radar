"""Tests for author/keyword blocklist filtering and near-duplicate deal clustering."""

from __future__ import annotations

import base64
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import reset_settings_cache
from app.connectors.base import CredentialContext, NormalizedNote, PlatformConnector
from app.connectors.registry import ConnectorRegistry
from app.llm.summarizer import TopicSummarizer, cluster_similar_notes
from app.models.entities import Note, PlatformCredential, Topic
from app.services.crawler import crawl_topic_by_id, reset_crawler_runtime_state
from app.services.media_storage import get_media_root
from app.services.reporting import select_report_candidates

PNG_1X1_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.mark.asyncio
async def test_blocklist_api_crawler_reporting_and_config_io(
    api_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    reset_crawler_runtime_state()

    # 1. Update blocklist via API & quick-add author
    put_resp = await api_client.put(
        "/api/v1/settings/blocklist",
        json={
            "enabled": True,
            "blocked_authors": ["引流营销号"],
            "blocked_keywords": ["私信领资料"],
        },
    )
    assert put_resp.status_code == 200
    assert put_resp.json()["blocked_authors"] == ["引流营销号"]

    add_resp = await api_client.post(
        "/api/v1/settings/blocklist/authors",
        json={"author": "另一个广告号"},
    )
    assert add_resp.status_code == 200
    assert set(add_resp.json()["blocked_authors"]) == {"引流营销号", "另一个广告号"}

    # 2. Crawler filters out blocked author & keyword notes
    class BlocklistStubConnector(PlatformConnector):
        platform_name = "xiaohongshu"

        async def verify_auth(self, credential: CredentialContext):  # type: ignore[override]
            raise NotImplementedError

        async def search_notes(
            self,
            keyword: str,
            limit: int,
            credential: CredentialContext,
            *,
            sort: str = "general",
        ) -> list[NormalizedNote]:
            return [
                NormalizedNote(
                    platform="xiaohongshu",
                    platform_note_id="blk_1",
                    title="正常港卡返现攻略",
                    content="实测满5000返225",
                    author_name="真实博主",
                    note_url="https://www.xiaohongshu.com/explore/blk_1",
                    likes=100,
                    matched_keyword=keyword,
                ),
                NormalizedNote(
                    platform="xiaohongshu",
                    platform_note_id="blk_2",
                    title="港卡大毛",
                    content="正规攻略",
                    author_name="引流营销号",
                    note_url="https://www.xiaohongshu.com/explore/blk_2",
                    likes=900,
                    matched_keyword=keyword,
                ),
                NormalizedNote(
                    platform="xiaohongshu",
                    platform_note_id="blk_3",
                    title="免费领教程",
                    content="加我私信领资料",
                    author_name="普通人",
                    note_url="https://www.xiaohongshu.com/explore/blk_3",
                    likes=800,
                    matched_keyword=keyword,
                ),
            ]

        async def fetch_note_detail(
            self,
            note_id: str,
            credential: CredentialContext,
            xsec_token: str | None = None,
        ) -> NormalizedNote | None:
            return None

    reg = ConnectorRegistry()
    reg.register(("xiaohongshu", "live_api"), BlocklistStubConnector)

    db_session.add(
        PlatformCredential(
            name="Cred",
            platform="xiaohongshu",
            auth_type="cookie",
            cookie_str="a1=test; web_session=test",
            is_active=True,
            status="valid",
        )
    )
    topic = Topic(
        name="黑名单测试主题",
        platform="xiaohongshu",
        keywords_json=["港卡"],
        connector_mode="live_api",
        max_notes_per_run=10,
        enabled=True,
    )
    db_session.add(topic)
    await db_session.commit()
    await db_session.refresh(topic)

    run, new_cnt, _ = await crawl_topic_by_id(db_session, topic.id, registry=reg)
    assert run.status == "success"
    assert new_cnt == 1

    # 3. select_report_candidates also filters existing DB notes matching blocklist
    now = datetime.now(UTC)
    db_session.add(
        Note(
            platform="xiaohongshu",
            platform_note_id="blk_db_spam",
            title="旧广告",
            content="私信领资料",
            author_name="路人",
            note_url="https://www.xiaohongshu.com/explore/blk_db_spam",
            first_seen_at=now,
            last_seen_at=now,
            latest_heat_score=999.0,
        )
    )
    await db_session.commit()
    candidates = await select_report_candidates(db_session, days=7)
    cand_ids = {n.platform_note_id for n in candidates}
    assert "blk_1" in cand_ids
    assert "blk_db_spam" not in cand_ids

    # 4. Config export/import round-trip includes blocklist
    exp = await api_client.get("/api/v1/settings/export?sections=blocklist")
    assert exp.status_code == 200
    bundle = exp.json()
    assert bundle["blocklist"]["blocked_keywords"] == ["私信领资料"]


def test_cluster_similar_notes_and_image_dedup() -> None:
    reset_settings_cache()
    root = get_media_root()
    now = datetime.now(UTC)

    notes: list[Note] = []
    for nid, title, heat in (
        ("dup_a", "汇丰Pulse信用卡香港消费满5000返225活动攻略", 500.0),
        ("dup_b", "汇丰Pulse信用卡香港消费满5000返225活动攻略！", 300.0),
        ("uniq_c", "联通周末充话费满100减10元入口汇总", 200.0),
    ):
        ndir = root / "notes" / "xiaohongshu" / nid
        ndir.mkdir(parents=True, exist_ok=True)
        local_imgs = []
        for pos in range(3):
            p = ndir / f"img_{pos:02d}.png"
            p.write_bytes(PNG_1X1_BYTES)
            local_imgs.append(
                {
                    "index": pos,
                    "rel_path": p.relative_to(root).as_posix(),
                    "mime_type": "image/png",
                }
            )
        notes.append(
            Note(
                platform="xiaohongshu",
                platform_note_id=nid,
                title=title,
                content="同一活动详情说明",
                note_url=f"https://www.xiaohongshu.com/explore/{nid}",
                local_images_json=local_imgs,
                latest_heat_score=heat,
                first_seen_at=now,
                last_seen_at=now,
            )
        )

    cmap = cluster_similar_notes(notes)
    assert cmap["dup_a"] == (1, True)
    assert cmap["dup_b"] == (1, False)
    assert "uniq_c" not in cmap

    summarizer = TopicSummarizer()
    msgs = summarizer.build_messages("港卡羊毛", notes, include_images=True)
    meta = summarizer.last_analysis_meta
    assert meta["duplicate_clusters_count"] == 1
    assert meta["images_dedup_skipped_count"] == 3
    # 3 images from dup_a + 0 from dup_b (cluster already >= 2) + 3 from uniq_c = 6
    assert meta["images_sent_count"] == 6
    assert "[同活动聚合组 #1 · 代表帖]" in msgs[1]["content"][0]["text"]
    assert "[同活动聚合组 #1 · 相似帖]" in msgs[1]["content"][0]["text"]
