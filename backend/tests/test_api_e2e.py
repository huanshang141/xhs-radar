"""Full FastAPI end-to-end API tests including secret masking, SPA route isolation, and lifecycle."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

import app.db as db_module
from app.config import reset_settings_cache
from app.main import create_app


@pytest.mark.asyncio
async def test_full_api_e2e_workflow_and_secret_masking(
    api_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Health & OpenAPI check
    health_resp = await api_client.get("/healthz")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"
    assert health_resp.json()["db"] == "ok"

    openapi_resp = await api_client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    assert "/api/v1/topics" in openapi_resp.json()["paths"]

    # 2. Store credential with synthetic secret cookie & verify masking
    raw_secret_cookie = "a1=secret_synth_a1_value; web_session=secret_synth_ws_998877"
    cred_resp = await api_client.post(
        "/api/v1/credentials",
        json={
            "name": "Synthetic XHS Cred",
            "platform": "xiaohongshu",
            "auth_type": "curl",
            "raw_input": (
                f"curl 'https://edith.xiaohongshu.com/api/sns/web/v1/user/selfinfo' "
                f"-H 'cookie: {raw_secret_cookie}' "
                f"-H 'user-agent: SynthBrowser/1.0' "
                f"-H 'x-s: XYS_should_be_stripped'"
            ),
            "is_active": True,
        },
    )
    assert cred_resp.status_code == 201
    cred_json = cred_resp.json()
    assert "secret_synth_ws_998877" not in json.dumps(cred_json)
    assert "x-s" not in cred_json["header_keys"]
    assert "user-agent" in cred_json["header_keys"]

    # 3. Create & activate LLM Provider and verify API key masking
    secret_api_key = "sk-synthetic-secret-key-9876543210"
    prov_resp = await api_client.post(
        "/api/v1/providers",
        json={
            "name": "Mock OpenAI Provider",
            "provider_type": "openai_compat",
            "base_url": "https://mock.llm.local/v1",
            "api_key": secret_api_key,
            "model": "deepseek-chat",
            "is_active": True,
        },
    )
    assert prov_resp.status_code == 201
    prov_json = prov_resp.json()
    assert secret_api_key not in json.dumps(prov_json)
    assert "****" in prov_json["api_key_masked"]

    # 4. Create notification channel with secret & verify masking
    smtp_secret = "super-secret-smtp-pass-4455"
    webhook_secret = "SEC_webhook_secret_token_6677"
    ch_resp = await api_client.post(
        "/api/v1/channels",
        json={
            "name": "DingTalk Secret Channel",
            "channel_type": "webhook",
            "webhook_format": "dingtalk",
            "config_json": {
                "url": "https://oapi.dingtalk.com/robot/send?access_token=abc123secret",
                "secret": webhook_secret,
            },
            "enabled": True,
        },
    )
    assert ch_resp.status_code == 201
    ch_json = ch_resp.json()
    assert webhook_secret not in json.dumps(ch_json)
    assert "abc123secret" not in json.dumps(ch_json)

    smtp_ch_resp = await api_client.post(
        "/api/v1/channels",
        json={
            "name": "SMTP Secret Channel",
            "channel_type": "email_smtp",
            "config_json": {
                "host": "smtp.example.com",
                "port": 587,
                "username": "user@example.com",
                "password": smtp_secret,
                "from_addr": "radar@example.com",
                "to_addrs": ["dest@example.com"],
            },
            "enabled": False,
        },
    )
    assert smtp_ch_resp.status_code == 201
    assert smtp_secret not in json.dumps(smtp_ch_resp.json())

    # Verify list endpoints and /overview also mask all secrets
    for path in ("/api/v1/credentials", "/api/v1/providers", "/api/v1/channels", "/api/v1/overview"):
        dump = json.dumps((await api_client.get(path)).json())
        assert "secret_synth_ws_998877" not in dump
        assert secret_api_key not in dump
        assert webhook_secret not in dump
        assert smtp_secret not in dump

    # 5. Create fixture topic + rss_stub topic -> run fixture twice for dedup
    topic_resp = await api_client.post(
        "/api/v1/topics",
        json={
            "name": "E2E Coffee Radar",
            "platform": "xiaohongshu",
            "keywords": ["手冲咖啡"],
            "connector_mode": "fixture",
            "max_notes_per_run": 3,
            "enabled": True,
        },
    )
    assert topic_resp.status_code == 201
    topic_id = topic_resp.json()["id"]

    run1 = await api_client.post(f"/api/v1/topics/{topic_id}/run")
    assert run1.status_code == 200
    assert run1.json()["new_notes"] == 3

    run2 = await api_client.post(f"/api/v1/topics/{topic_id}/run")
    assert run2.status_code == 200
    assert run2.json()["new_notes"] == 0
    assert run2.json()["updated_notes"] == 3

    # Verify rss_stub multi-platform topic also works seamlessly
    rss_resp = await api_client.post(
        "/api/v1/topics",
        json={
            "name": "E2E RSS Tech",
            "platform": "rss",
            "keywords": ["LLM"],
            "connector_mode": "rss_stub",
            "max_notes_per_run": 2,
            "enabled": True,
        },
    )
    assert rss_resp.status_code == 201
    rss_run = await api_client.post(f"/api/v1/topics/{rss_resp.json()['id']}/run")
    assert rss_run.status_code == 200
    assert rss_run.json()["new_notes"] == 2

    # 6. Inspect notes, note detail snapshots, and trends
    notes_resp = await api_client.get(f"/api/v1/notes?topic_id={topic_id}")
    assert notes_resp.status_code == 200
    notes_data = notes_resp.json()
    assert notes_data["total"] == 3
    first_note_id = notes_data["items"][0]["id"]

    detail_resp = await api_client.get(f"/api/v1/notes/{first_note_id}")
    assert detail_resp.status_code == 200
    assert len(detail_resp.json()["snapshots"]) == 2

    trends_resp = await api_client.get(f"/api/v1/trends?topic_id={topic_id}&days=7&bucket=day")
    assert trends_resp.status_code == 200
    assert trends_resp.json()["summary_metrics"]["total_notes"] == 3

    # 7. Mock LLM completion for report generation + dry-run dispatch
    class FakeAdapter:
        provider_type = "openai_compat"

        async def complete(self, messages: list[dict[str, str]], *, json_mode: bool = False) -> str:
            return json.dumps(
                {
                    "executive_summary": "E2E LLM Summary for Coffee Radar.",
                    "key_insights": ["Pour-over gear engagement rose sharply."],
                    "user_interest_highlights": [],
                    "overall_sentiment": "positive",
                    "recommended_actions": ["Track grinder comparisons next week."],
                }
            )

        async def health_check(self) -> dict[str, Any]:
            return {"ok": True, "latency_ms": 12.0, "model": "deepseek-chat", "reply_preview": "OK"}

    monkeypatch.setattr("app.services.reporting.llm_registry.create", lambda *a, **kw: FakeAdapter())

    rep_resp = await api_client.post(
        "/api/v1/reports/generate",
        json={
            "topic_id": topic_id,
            "days": 7,
            "channel_ids": [ch_json["id"]],
            "dry_run": True,
            "allow_extractive_fallback": False,
        },
    )
    assert rep_resp.status_code == 201
    rep_data = rep_resp.json()
    assert rep_data["note_count"] == 3
    assert "E2E LLM Summary for Coffee Radar." in rep_data["summary_markdown"]
    assert len(rep_data["dispatch_log"]) == 1
    assert rep_data["dispatch_log"][0]["dry_run"] is True

    # Dispatch existing report dry-run
    disp_resp = await api_client.post(
        f"/api/v1/reports/{rep_data['id']}/dispatch",
        json={"channel_ids": [ch_json["id"]], "dry_run": True},
    )
    assert disp_resp.status_code == 200
    assert len(disp_resp.json()["results"]) == 1


@pytest.mark.asyncio
async def test_spa_route_isolation_when_serve_frontend_dist_enabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<!doctype html><html><body>XHS Radar SPA</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")

    db_file = tmp_path / "spa_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("SERVE_FRONTEND_DIST", "true")
    monkeypatch.setenv("FRONTEND_DIST_DIR", str(dist_dir))
    reset_settings_cache()

    await db_module.configure_database(f"sqlite+aiosqlite:///{db_file}")
    await db_module.init_db()

    application = create_app()
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://testserver") as client:
        # Client SPA routes return index.html
        for route in ("/", "/topics", "/notes", "/trends", "/reports", "/settings"):
            resp = await client.get(route)
            assert resp.status_code == 200
            assert "XHS Radar SPA" in resp.text

        # Static asset served
        js_resp = await client.get("/assets/app.js")
        assert js_resp.status_code == 200
        assert "console.log" in js_resp.text

        # API & system routes remain isolated (do NOT fall back to index.html)
        api_404 = await client.get("/api/v1/does-not-exist")
        assert api_404.status_code == 404
        assert "XHS Radar SPA" not in api_404.text

        health = await client.get("/healthz")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        openapi = await client.get("/openapi.json")
        assert openapi.status_code == 200
        assert "paths" in openapi.json()

    await db_module.async_engine.dispose()
