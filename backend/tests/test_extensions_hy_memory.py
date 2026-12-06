"""Tests for LocalSqliteMemoryStore, HyMemorySdkAdapter, and AssistantOrchestrator skills."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.extensions.hy_memory_adapter import HyMemorySdkAdapter, LocalSqliteMemoryStore
from app.extensions.memory_base import CHAT_LAYERS, MEMORY_MODES, MEMORY_SCENES
from app.extensions.orchestrator import AssistantOrchestrator
from app.models.entities import Topic


@pytest.mark.asyncio
async def test_local_sqlite_memory_store_scenes_modes_layers_and_expiry(
    db_session: AsyncSession,
) -> None:
    store = LocalSqliteMemoryStore(session=db_session)
    assert store.backend_name == "local_sqlite"

    # Persist records across all L0-L7 layers in chat scene and working/coding scenes
    for idx, layer in enumerate(CHAT_LAYERS):
        mode = MEMORY_MODES[idx % len(MEMORY_MODES)]
        expires_at = (
            datetime.now(UTC) - timedelta(hours=1)
            if layer == "L7_INTENTION"
            else None
        )
        await store.remember(
            user_id="alice",
            content=f"Memory item for {layer} about coffee trends",
            scene="chat",
            layer=layer,
            mode=mode,  # type: ignore[arg-type]
            metadata={"idx": idx},
            expires_at=expires_at,
        )

    # Also add an active future L7_INTENTION
    await store.remember(
        user_id="alice",
        content="Upcoming coffee festival reminder active intention",
        scene="chat",
        layer="L7_INTENTION",
        mode="ultra",
        expires_at=datetime.now(UTC) + timedelta(days=2),
    )

    # Add 2 more L2_FACT memories so >= 3 facts exist for System 2 schema consolidation
    await store.remember(
        user_id="alice",
        content="Fact 2: likes cold brew extraction guides",
        scene="chat",
        layer="L2_FACT",
        mode="pro",
    )
    await store.remember(
        user_id="alice",
        content="Fact 3: tracks espresso grinder reviews",
        scene="chat",
        layer="L2_FACT",
        mode="pro",
    )

    # Working and coding scenes
    await store.remember(
        user_id="alice",
        content="WorkingFact: weekly digest prefers markdown links",
        scene="working",
        layer="WorkingFact",
        mode="pro",
    )
    await store.remember(
        user_id="alice",
        content="Coding diff chain: refactored connector registry",
        scene="coding",
        layer="DiffChain",
        mode="lite",
    )
    await db_session.commit()

    # Recall in chat scene should filter out the expired L7_INTENTION
    recalled_chat = await store.recall(user_id="alice", query="coffee", scene="chat", limit=20)
    contents = [m.content for m in recalled_chat]
    assert "Memory item for L7_INTENTION about coffee trends" not in contents
    assert "Upcoming coffee festival reminder active intention" in contents
    assert any(m.layer == "L0_BASIC_INFO" for m in recalled_chat)
    assert any(m.layer == "L6_SCHEMA" for m in recalled_chat)

    # Scene filtering works
    recalled_working = await store.recall(user_id="alice", query="markdown", scene="working")
    assert len(recalled_working) == 1
    assert recalled_working[0].scene == "working"

    listed_coding = await store.list_memories(user_id="alice", scene="coding")
    assert len(listed_coding) == 1
    assert listed_coding[0].mode == "lite"

    # System 2 evolve() demotes expired intentions and synthesizes L6_SCHEMA from >= 3 facts
    evolve_res = await store.evolve(user_id="alice")
    assert evolve_res["backend"] == "local_sqlite"
    assert evolve_res["expired_demoted"] == 1
    assert evolve_res["schema_created"] is True


@pytest.mark.asyncio
async def test_hy_memory_sdk_adapter_fallback_and_assistant_orchestrator(
    db_session: AsyncSession,
    api_client: AsyncClient,
) -> None:
    adapter = HyMemorySdkAdapter(session=db_session)
    # Without MEMORY_LLM_* and hy_memory package, cleanly falls back to local_sqlite
    assert adapter.backend_name == "local_sqlite"

    # Seed a fixture topic so Assistant skills have data to work with
    topic = Topic(
        name="Assistant Coffee Topic",
        platform="xiaohongshu",
        keywords_json=["特调咖啡"],
        connector_mode="fixture",
        max_notes_per_run=3,
        enabled=True,
    )
    db_session.add(topic)
    await db_session.commit()
    await db_session.refresh(topic)

    orchestrator = AssistantOrchestrator(memory_store=adapter)

    # 1. TriggerTopicCrawlSkill
    crawl_res = await orchestrator.handle_query(
        query="crawl latest notes now",
        session=db_session,
        user_id="bob",
        scene="working",
    )
    assert crawl_res["skill_used"] == "trigger_topic_crawl"
    assert crawl_res["result"]["triggered"] is True
    assert crawl_res["result"]["new_notes"] == 3

    # 2. SearchSavedNotesSkill (and verifies episodic memory from step 1 / prior memory is recalled)
    await adapter.remember(
        user_id="bob",
        content="Bob tracks 特调咖啡 recipes and heat scores",
        scene="working",
        layer="L2_FACT",
        mode="pro",
    )
    search_res = await orchestrator.handle_query(
        query="search 特调咖啡",
        session=db_session,
        user_id="bob",
        scene="working",
    )
    assert search_res["skill_used"] == "search_saved_notes"
    assert search_res["result"]["count"] >= 1
    assert len(search_res["recalled_memories"]) >= 1
    assert any("特调咖啡" in m["content"] for m in search_res["recalled_memories"])

    # 3. TopicTrendBriefSkill
    trend_res = await orchestrator.handle_query(
        query="show heat trend summary",
        session=db_session,
        user_id="bob",
        scene="chat",
    )
    assert trend_res["skill_used"] == "topic_trend_brief"
    assert trend_res["result"]["summary_metrics"]["total_notes"] >= 3
    await db_session.commit()

    # Verify /api/v1/extensions/* endpoints
    status_resp = await api_client.get("/api/v1/extensions/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["memory_backend"] == "local_sqlite"
    assert status_data["memory_modes"] == MEMORY_MODES
    assert status_data["scenes"] == MEMORY_SCENES
    skill_names = {s["name"] for s in status_data["skills"]}
    assert {"search_saved_notes", "topic_trend_brief", "trigger_topic_crawl"} <= skill_names

    mem_create = await api_client.post(
        "/api/v1/extensions/memories",
        json={
            "user_id": "bob",
            "content": "Prefer concise bulleted summaries",
            "scene": "chat",
            "layer": "L4_IDENTITY",
            "mode": "ultra",
        },
    )
    assert mem_create.status_code == 201

    mem_list = await api_client.get("/api/v1/extensions/memories?user_id=bob&scene=chat")
    assert mem_list.status_code == 200
    assert any(m["layer"] == "L4_IDENTITY" for m in mem_list.json()["items"])

    query_resp = await api_client.post(
        "/api/v1/extensions/assistant/query",
        json={"query": "summarize trends", "user_id": "bob", "scene": "chat"},
    )
    assert query_resp.status_code == 200
    assert query_resp.json()["skill_used"] == "topic_trend_brief"
