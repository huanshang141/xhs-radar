"""Tests for app locale settings, customizable LLM report prompts, and SQLite migration."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import create_engine_and_sessionmaker, init_db
from app.models.entities import LLMProvider, Topic
from app.services.crawler import crawl_topic_by_id
from app.services.prompts import (
    DEFAULT_SYSTEM_PROMPT_ZH,
    DEFAULT_USER_PROMPT_TEMPLATE_ZH,
    render_prompt_template,
)


def test_render_prompt_template_preserves_json_braces() -> None:
    tpl = 'Theme={{topic_name}}, JSON={"a": 1, "b": "{{unknown_var}}"}, Count={{note_count}}'
    rendered = render_prompt_template(
        tpl,
        {"topic_name": "手冲咖啡", "note_count": "5"},
    )
    assert 'Theme=手冲咖啡' in rendered
    assert '{"a": 1, "b": "{{unknown_var}}"}' in rendered
    assert 'Count=5' in rendered


@pytest.mark.asyncio
async def test_app_locale_settings_api(api_client: AsyncClient) -> None:
    # Default should be zh-CN
    r1 = await api_client.get("/api/v1/settings/app")
    assert r1.status_code == 200
    assert r1.json()["locale"] == "zh-CN"
    assert "zh-CN" in r1.json()["supported_locales"]
    assert "en-US" in r1.json()["supported_locales"]

    # Switch to en-US
    r2 = await api_client.patch("/api/v1/settings/app", json={"locale": "en-US"})
    assert r2.status_code == 200
    assert r2.json()["locale"] == "en-US"

    r3 = await api_client.get("/api/v1/settings/app")
    assert r3.status_code == 200
    assert r3.json()["locale"] == "en-US"

    # Invalid locale rejected cleanly
    bad = await api_client.patch("/api/v1/settings/app", json={"locale": "fr-FR"})
    assert bad.status_code == 422

    # Switch back to zh-CN
    r4 = await api_client.patch("/api/v1/settings/app", json={"locale": "zh-CN"})
    assert r4.status_code == 200
    assert r4.json()["locale"] == "zh-CN"


@pytest.mark.asyncio
async def test_prompt_settings_crud_preview_and_reset(api_client: AsyncClient) -> None:
    res = await api_client.get("/api/v1/settings/prompts")
    assert res.status_code == 200
    data = res.json()
    assert data["is_custom"] is False
    assert data["active_version"] == 1
    assert data["system_prompt"] == DEFAULT_SYSTEM_PROMPT_ZH
    assert data["user_prompt_template"] == DEFAULT_USER_PROMPT_TEMPLATE_ZH
    assert len(data["variables"]) >= 5
    assert len(data["presets"]) >= 4
    assert len(data["versions"]) == 1

    # Empty strings rejected
    bad = await api_client.put(
        "/api/v1/settings/prompts",
        json={"system_prompt": "   ", "user_prompt_template": "{{notes_list}}"},
    )
    assert bad.status_code == 422

    # Save custom prompt -> creates v2
    custom_sys = "你是一位只关注高性价比的咖啡分析师。"
    custom_user = "主题={{topic_name}} | 天数={{period_days}} | 数量={{note_count}}\n{{notes_list}}"
    put_res = await api_client.put(
        "/api/v1/settings/prompts",
        json={
            "system_prompt": custom_sys,
            "user_prompt_template": custom_user,
            "name": "咖啡高性价比版",
            "change_note": "聚焦平价器材",
        },
    )
    assert put_res.status_code == 200
    v2_data = put_res.json()
    assert v2_data["is_custom"] is True
    assert v2_data["active_version"] == 2
    assert v2_data["active_version_name"] == "咖啡高性价比版"
    assert v2_data["system_prompt"] == custom_sys
    assert len(v2_data["versions"]) == 2
    v1_id = next(v["id"] for v in v2_data["versions"] if v["version"] == 1)
    v2_id = v2_data["active_version_id"]

    # Cannot delete currently active version
    del_active = await api_client.delete(f"/api/v1/settings/prompts/versions/{v2_id}")
    assert del_active.status_code == 400

    # Preview renders variables and appends JSON schema guardrail automatically
    prev_res = await api_client.post(
        "/api/v1/settings/prompts/preview",
        json={"system_prompt": custom_sys, "user_prompt_template": custom_user, "days": 14},
    )
    assert prev_res.status_code == 200
    prev_data = prev_res.json()
    assert custom_sys in prev_data["system_prompt"]
    assert "user_interest_highlights" in prev_data["system_prompt"]
    assert "天数=14" in prev_data["user_prompt"]
    assert prev_data["used_real_notes"] is False
    assert prev_data["sample_note_count"] >= 2

    # Rollback to v1 via activate endpoint -> v2 remains in history!
    act_res = await api_client.post(f"/api/v1/settings/prompts/versions/{v1_id}/activate")
    assert act_res.status_code == 200
    assert act_res.json()["active_version"] == 1
    assert act_res.json()["is_custom"] is False
    assert len(act_res.json()["versions"]) == 2

    # Activate v2 again, then reset -> activates v1 while preserving v2 in history
    await api_client.post(f"/api/v1/settings/prompts/versions/{v2_id}/activate")
    rst_res = await api_client.post("/api/v1/settings/prompts/reset")
    assert rst_res.status_code == 200
    assert rst_res.json()["is_custom"] is False
    assert rst_res.json()["active_version"] == 1
    assert len(rst_res.json()["versions"]) == 2

    # Inactive v2 can be deleted cleanly
    del_v2 = await api_client.delete(f"/api/v1/settings/prompts/versions/{v2_id}")
    assert del_v2.status_code == 200
    versions_after = (await api_client.get("/api/v1/settings/prompts/versions")).json()
    assert len(versions_after) == 1


@pytest.mark.asyncio
async def test_custom_prompts_flow_into_report_generation(
    db_session: AsyncSession,
    api_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_requests: list[dict[str, Any]] = []

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append(body)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "executive_summary": "自定义提示词生成的中文简报。",
                                    "key_insights": ["洞察 1"],
                                    "user_interest_highlights": [],
                                    "overall_sentiment": "positive",
                                    "recommended_actions": ["行动 1"],
                                }
                            ),
                        },
                    }
                ]
            },
        )

    transport = httpx.MockTransport(mock_handler)
    orig_create = __import__("app.llm.registry", fromlist=["llm_registry"]).llm_registry.create

    def patched_create(provider_type: str, **kwargs: Any) -> Any:
        kwargs["http_client"] = httpx.AsyncClient(transport=transport)
        return orig_create(provider_type, **kwargs)

    monkeypatch.setattr("app.services.reporting.llm_registry.create", patched_create)

    # Configure active LLM provider
    provider = LLMProvider(
        name="Mock Custom Prompt LLM",
        provider_type="openai_compat",
        base_url="https://mock.llm.local/v1",
        api_key="sk-synth-custom-prompt-123",
        model="mock-chat",
        is_active=True,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    db_session.add(provider)
    await db_session.commit()

    # Save custom global prompt (deliberately omitting JSON schema keys to verify guardrail)
    await api_client.put(
        "/api/v1/settings/prompts",
        json={
            "system_prompt": "GLOBAL_MARKER: 请用极简风格分析笔记。",
            "user_prompt_template": "USER_TPL_MARKER 主题={{topic_name}} 关键词={{keywords}}\n{{notes_list}}",
        },
    )

    # Create topic with topic-specific custom_prompt
    topic_res = await api_client.post(
        "/api/v1/topics",
        json={
            "name": "手冲咖啡测试",
            "platform": "xiaohongshu",
            "keywords": ["手冲咖啡"],
            "connector_mode": "fixture",
            "max_notes_per_run": 3,
            "custom_prompt": "TOPIC_MARKER: 忽略广告，只看真实测评。",
            "enabled": True,
        },
    )
    assert topic_res.status_code == 201
    topic_id = topic_res.json()["id"]
    assert topic_res.json()["custom_prompt"] == "TOPIC_MARKER: 忽略广告，只看真实测评。"

    topic_obj = await db_session.get(Topic, topic_id)
    assert topic_obj is not None
    await crawl_topic_by_id(db_session, topic_id)

    # Generate report with one-off custom_prompt_override
    rep_res = await api_client.post(
        "/api/v1/reports/generate",
        json={
            "topic_id": topic_id,
            "days": 7,
            "include_already_reported": True,
            "custom_prompt_override": "OVERRIDE_MARKER: 重点关注 300 元以下器具。",
        },
    )
    assert rep_res.status_code == 201
    assert "自定义提示词生成的中文简报" in rep_res.json()["summary_markdown"]
    assert rep_res.json()["prompt_version_id"] is not None
    assert "v2" in (rep_res.json()["prompt_version_label"] or "")

    assert len(captured_requests) == 1
    sent_messages = captured_requests[0]["messages"]
    sys_msg = sent_messages[0]["content"]
    user_msg = sent_messages[1]["content"]

    assert "GLOBAL_MARKER" in sys_msg
    assert "TOPIC_MARKER" in sys_msg
    assert "OVERRIDE_MARKER" in sys_msg
    assert "user_interest_highlights" in sys_msg
    assert "USER_TPL_MARKER 主题=手冲咖啡测试" in user_msg


@pytest.mark.asyncio
async def test_idempotent_sqlite_migration_adds_custom_prompt_column(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy.db"
    engine, _ = create_engine_and_sessionmaker(f"sqlite+aiosqlite:///{db_file}")
    try:
        # Simulate a legacy `topics` table without `custom_prompt`
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    CREATE TABLE topics (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name VARCHAR(120) NOT NULL UNIQUE,
                        platform VARCHAR(40) NOT NULL,
                        keywords_json JSON NOT NULL,
                        connector_mode VARCHAR(32) NOT NULL,
                        schedule_cron VARCHAR(64),
                        schedule_interval_minutes INTEGER,
                        max_notes_per_run INTEGER NOT NULL,
                        report_schedule_cron VARCHAR(64),
                        enabled BOOLEAN NOT NULL,
                        last_run_at DATETIME,
                        next_run_at DATETIME,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL
                    )
                    """
                )
            )
        await init_db(engine)
        await init_db(engine)  # Safe to run twice

        async with engine.begin() as conn:
            cols = (await conn.execute(text("PRAGMA table_info(topics)"))).fetchall()
            col_names = {row[1] for row in cols}
            assert "custom_prompt" in col_names
    finally:
        await engine.dispose()
