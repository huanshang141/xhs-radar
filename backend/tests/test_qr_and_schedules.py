"""Tests for Xiaohongshu QR code login, Cron humanizer, and decoupled ScheduleJob API."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import reset_settings_cache
from app.models.entities import PlatformCredential, ScheduleJob, Topic
from app.services.cron_utils import describe_cron, preview_cron_runs
from app.services.xhs_qr_auth import XhsQrAuthService


def test_cron_humanizer_and_next_runs() -> None:
    d1 = describe_cron("0 9 * * *", "Asia/Shanghai")
    assert "每天 09:00" in d1["zh-CN"]
    assert "Daily at 09:00" in d1["en-US"]

    d2 = describe_cron("30 8 * * 1-5", "Asia/Shanghai")
    assert "工作日" in d2["zh-CN"]

    d3 = describe_cron("0 9,21 * * *", "Asia/Shanghai")
    assert "09:00" in d3["zh-CN"] and "21:00" in d3["zh-CN"]

    runs = preview_cron_runs("0 9 * * *", "Asia/Shanghai", count=3)
    assert len(runs) == 3
    assert all("09:00:00" in r for r in runs)


@pytest.mark.asyncio
async def test_xhs_qr_auth_full_lifecycle_and_expiration(
    db_session: AsyncSession,
) -> None:
    status_sequence = [0, 1, 2]
    poll_idx = 0

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_idx
        url_str = str(request.url)
        if "xiaohongshu.com/explore" in url_str:
            return httpx.Response(
                200,
                text="<html></html>",
                headers={"set-cookie": "abRequestId=req_demo_1; Path=/"},
            )
        if "/api/sns/web/v1/login/activate" in url_str:
            return httpx.Response(
                200,
                json={"code": 0, "success": True, "data": {"session": "guest_sess_1"}},
            )
        if "/api/sns/web/v1/login/qrcode/create" in url_str:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "success": True,
                    "data": {
                        "qr_id": "qr_123456",
                        "code": "654321",
                        "url": "https://www.xiaohongshu.com/mobile/login?qrId=qr_123456",
                    },
                },
            )
        if "/api/sns/web/v1/login/qrcode/status" in url_str:
            cur = status_sequence[min(poll_idx, len(status_sequence) - 1)]
            poll_idx += 1
            if cur == 2:
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "success": True,
                        "data": {
                            "code_status": 2,
                            "login_info": {"session": "real_web_session_xyz", "user_id": "u_999"},
                        },
                    },
                    headers={"set-cookie": "web_session=real_web_session_xyz; Path=/"},
                )
            return httpx.Response(
                200,
                json={"code": 0, "success": True, "data": {"code_status": cur}},
            )
        if "/api/sns/web/v1/user/selfinfo" in url_str:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "success": True,
                    "data": {"guest": False, "user_id": "u_999", "nickname": "扫码测试号"},
                },
            )
        return httpx.Response(404, json={"success": False})

    svc = XhsQrAuthService()
    async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as client:
        sess = await svc.start_session(name="我的扫码账号", http_client=client)
        assert sess.status == "pending"
        assert sess.qr_image_data_url.startswith("data:image/svg+xml")
        assert sess.expires_in_seconds > 100

        # Poll 1 -> pending (0)
        s1, c1 = await svc.poll_session(sess.session_id, db_session, http_client=client)
        assert s1.status == "pending"
        assert c1 is None

        # Poll 2 -> scanned (1)
        s2, c2 = await svc.poll_session(sess.session_id, db_session, http_client=client)
        assert s2.status == "scanned"
        assert c2 is None

        # Poll 3 -> confirmed (2), auto-persists PlatformCredential
        s3, c3 = await svc.poll_session(sess.session_id, db_session, http_client=client)
        assert s3.status == "confirmed"
        assert s3.nickname == "扫码测试号"
        assert c3 is not None
        assert c3.auth_type == "qr_login"
        assert c3.status == "valid"
        assert c3.is_active is True
        assert "real_web_session_xyz" in (c3.cookie_str or "")

        # Verify persisted in DB
        db_cred = (
            await db_session.execute(
                select(PlatformCredential).where(PlatformCredential.id == c3.id)
            )
        ).scalar_one()
        assert db_cred.name == "我的扫码账号"

        # Test local TTL expiration handling
        sess_exp = await svc.start_session(http_client=client)
        sess_exp.expires_at = datetime.now(UTC) - timedelta(seconds=5)
        s_exp, c_exp = await svc.poll_session(sess_exp.session_id, db_session, http_client=client)
        assert s_exp.status == "expired"
        assert c_exp is None


@pytest.mark.asyncio
async def test_decoupled_schedules_crud_preview_run_and_cascade(
    db_session: AsyncSession,
    api_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Preview valid & invalid cron
    p_ok = await api_client.post(
        "/api/v1/schedules/preview-cron",
        json={"cron_expr": "0 9 * * *", "timezone": "Asia/Shanghai", "count": 3},
    )
    assert p_ok.status_code == 200
    assert p_ok.json()["valid"] is True
    assert "每天 09:00" in p_ok.json()["description_zh"]
    assert len(p_ok.json()["next_runs"]) == 3

    p_bad = await api_client.post(
        "/api/v1/schedules/preview-cron",
        json={"cron_expr": "bad cron", "timezone": "Asia/Shanghai"},
    )
    assert p_bad.status_code == 200
    assert p_bad.json()["valid"] is False

    # Create a topic decoupled from scheduling
    t_res = await api_client.post(
        "/api/v1/topics",
        json={
            "name": "解耦调度测试主题",
            "platform": "xiaohongshu",
            "keywords": ["露营"],
            "connector_mode": "fixture",
            "max_notes_per_run": 3,
            "schedule_cron": None,
            "schedule_interval_minutes": None,
            "report_schedule_cron": None,
            "enabled": True,
        },
    )
    assert t_res.status_code == 201
    topic_id = t_res.json()["id"]
    assert t_res.json()["schedule_count"] == 0

    # Create crawl schedule job + report schedule job
    crawl_job_res = await api_client.post(
        "/api/v1/schedules",
        json={
            "name": "露营每日采集",
            "job_type": "crawl",
            "topic_id": topic_id,
            "trigger_type": "cron",
            "cron_expr": "0 9 * * *",
            "timezone": "Asia/Shanghai",
            "max_notes_per_run": 3,
            "enabled": True,
        },
    )
    assert crawl_job_res.status_code == 201
    crawl_job_id = crawl_job_res.json()["id"]
    assert "每天 09:00" in crawl_job_res.json()["human_schedule_zh"]

    rep_job_res = await api_client.post(
        "/api/v1/schedules",
        json={
            "name": "露营每日报告",
            "job_type": "report",
            "topic_id": topic_id,
            "trigger_type": "interval",
            "interval_minutes": 720,
            "report_days": 7,
            "enabled": True,
        },
    )
    assert rep_job_res.status_code == 201
    rep_job_id = rep_job_res.json()["id"]

    # Topic now reflects schedule_count == 2
    topics_list = (await api_client.get("/api/v1/topics")).json()
    matched = next(t for t in topics_list if t["id"] == topic_id)
    assert matched["schedule_count"] == 2

    # Run crawl job manually via /schedules/{id}/run
    run_crawl = await api_client.post(f"/api/v1/schedules/{crawl_job_id}/run")
    assert run_crawl.status_code == 200
    assert run_crawl.json()["job"]["last_status"] == "success"
    assert run_crawl.json()["detail"]["new_notes"] == 3

    # Run report job manually with extractive fallback enabled
    monkeypatch.setenv("ALLOW_EXTRACTIVE_FALLBACK", "true")
    reset_settings_cache()
    run_rep = await api_client.post(f"/api/v1/schedules/{rep_job_id}/run")
    assert run_rep.status_code == 200
    assert run_rep.json()["job"]["last_status"] == "success"
    assert run_rep.json()["detail"]["note_count"] == 3

    # Deleting topic cascades its ScheduleJob rows cleanly
    del_topic = await api_client.delete(f"/api/v1/topics/{topic_id}")
    assert del_topic.status_code == 200

    remaining = (
        await db_session.execute(
            select(ScheduleJob).where(ScheduleJob.topic_id == topic_id)
        )
    ).scalars().all()
    assert remaining == []
    assert isinstance(Topic, type)


@pytest.mark.asyncio
async def test_xhs_qr_auth_edge_statuses_and_no_msg_leak(
    db_session: AsyncSession,
) -> None:
    """Unknown code_status must not leak XHS top-level msg='成功'; string '2', -1, and 4 are handled."""
    mode = {"case": "unknown"}

    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/explore":
            return httpx.Response(200, text="<html></html>", headers={"set-cookie": "abRequestId=req1"})
        if path == "/api/sns/web/v1/login/activate":
            return httpx.Response(200, json={"code": 0, "success": True, "data": {"session": "guest_s"}})
        if path == "/api/sns/web/v1/login/qrcode/create":
            return httpx.Response(
                200,
                json={"success": True, "data": {"qr_id": "qr_edge", "code": "654321", "url": "https://xhs/qr"}},
            )
        if path == "/api/sns/web/v1/login/qrcode/status":
            if mode["case"] == "unknown":
                return httpx.Response(200, json={"code": 0, "success": True, "msg": "成功", "data": {"code_status": 99}})
            if mode["case"] == "string_2":
                return httpx.Response(
                    200,
                    json={
                        "code": 0,
                        "success": True,
                        "msg": "成功",
                        "data": {"code_status": "2", "login_info": {"session": "real_sess_str2"}},
                    },
                )
            if mode["case"] == "error_4":
                return httpx.Response(200, json={"code": 0, "success": True, "msg": "成功", "data": {"code_status": 4}})
            if mode["case"] == "expired_neg1":
                return httpx.Response(200, json={"code": 0, "success": True, "msg": "成功", "data": {"code_status": -1}})
        if path == "/api/sns/web/v1/user/selfinfo":
            return httpx.Response(200, json={"success": True, "data": {"nickname": "测试号", "guest": False}})
        return httpx.Response(404)

    svc = XhsQrAuthService()
    async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as client:
        sess = await svc.start_session(name="边缘状态测试", http_client=client)
        s1, c1 = await svc.poll_session(sess.session_id, db_session, http_client=client)
        assert s1.status == "pending"
        assert "成功" not in s1.message
        assert c1 is None

        mode["case"] = "string_2"
        s2, c2 = await svc.poll_session(sess.session_id, db_session, http_client=client)
        assert s2.status == "confirmed"
        assert c2 is not None
        assert "real_sess_str2" in (c2.cookie_str or "")

        sess_err = await svc.start_session(name="取消测试", http_client=client)
        mode["case"] = "error_4"
        s4, _ = await svc.poll_session(sess_err.session_id, db_session, http_client=client)
        assert s4.status == "error"

        sess_exp = await svc.start_session(name="负一过期", http_client=client)
        mode["case"] = "expired_neg1"
        s_exp, _ = await svc.poll_session(sess_exp.session_id, db_session, http_client=client)
        assert s_exp.status == "expired"


@pytest.mark.asyncio
async def test_async_report_generation_tasks_lifecycle(
    api_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    monkeypatch.setenv("ALLOW_EXTRACTIVE_FALLBACK", "true")
    reset_settings_cache()

    # 1. Failing task when no candidate notes exist
    fail_res = await api_client.post(
        "/api/v1/reports/generate-async",
        json={"days": 7, "allow_extractive_fallback": True},
    )
    assert fail_res.status_code == 202
    fail_id = fail_res.json()["id"]

    # Wait briefly for background task to settle
    for _ in range(30):
        st = (await api_client.get(f"/api/v1/reports/tasks/{fail_id}")).json()
        if st["status"] in ("completed", "failed"):
            break
        await asyncio.sleep(0.05)
    assert st["status"] == "failed"
    assert st["error_message"]

    # 2. Seed a topic + crawl notes, then trigger async report generation
    t_res = await api_client.post(
        "/api/v1/topics",
        json={
            "name": "异步报告测试主题",
            "platform": "xiaohongshu",
            "keywords": ["AI工作流"],
            "connector_mode": "fixture",
            "max_notes_per_run": 3,
            "enabled": True,
        },
    )
    assert t_res.status_code == 201
    topic_id = t_res.json()["id"]
    run_res = await api_client.post(f"/api/v1/topics/{topic_id}/run")
    assert run_res.status_code == 200

    ok_res = await api_client.post(
        "/api/v1/reports/generate-async",
        json={
            "topic_id": topic_id,
            "days": 7,
            "include_already_reported": True,
            "dry_run": True,
            "allow_extractive_fallback": True,
        },
    )
    assert ok_res.status_code == 202
    ok_id = ok_res.json()["id"]

    done_task = None
    for _ in range(40):
        cur = (await api_client.get(f"/api/v1/reports/tasks/{ok_id}")).json()
        if cur["status"] in ("completed", "failed"):
            done_task = cur
            break
        await asyncio.sleep(0.05)

    assert done_task is not None
    assert done_task["status"] == "completed"
    assert done_task["progress"] == 100
    assert done_task["report_id"] is not None
    assert done_task["note_count"] == 3

    tasks_list = (await api_client.get("/api/v1/reports/tasks")).json()
    assert any(item["id"] == ok_id for item in tasks_list)


@pytest.mark.asyncio
async def test_xhs_qr_browser_mode_confirmation_and_http_406_error(
    db_session: AsyncSession,
) -> None:
    """Browser-mode pending_confirmed persists credential cleanly; HTTP 406/471 surfaces error."""
    from xhshow import SessionManager

    from app.services.xhs_qr_auth import XhsQrSession

    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/explore":
            return httpx.Response(200, text="<html></html>", headers={"set-cookie": "abRequestId=req1"})
        if path == "/api/sns/web/v1/login/activate":
            return httpx.Response(200, json={"code": 0, "success": True, "data": {"session": "guest_s"}})
        if path == "/api/sns/web/v1/login/qrcode/create":
            return httpx.Response(
                200,
                json={"success": True, "data": {"qr_id": "qr_406", "code": "111222", "url": "https://xhs/qr"}},
            )
        if path == "/api/sns/web/v1/login/qrcode/status":
            return httpx.Response(406, json={"code": -1, "success": False})
        if path == "/api/sns/web/v1/user/selfinfo":
            return httpx.Response(200, json={"success": True, "data": {"nickname": "浏览器扫码号", "guest": False}})
        return httpx.Response(404)

    svc = XhsQrAuthService()
    async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as client:
        # 1. Browser-mode confirmation via pending_confirmed
        sess = XhsQrSession(
            session_id="browser_test_sess",
            credential_name="小红书扫码会话",
            qr_id="browser",
            code="browser",
            qr_url="",
            qr_image_data_url="data:image/png;base64,iVBORw0KGgo=",
            cookies={},
            xhshow_session=SessionManager(),
            mode="browser",
            status="scanned",
            pending_confirmed={
                "cookie_str": "a1=real_a1; web_session=0400_real_session; webId=real_webid",
                "nickname": "浏览器扫码号",
                "user_id": "u_123",
                "user_agent": "TestUA/1.0",
            },
        )
        svc._sessions[sess.session_id] = sess

        polled, cred = await svc.poll_session(sess.session_id, db_session, http_client=client)
        assert polled.status == "confirmed"
        assert cred is not None
        assert cred.auth_type == "qr_login"
        assert cred.is_active is True
        assert cred.status == "valid"
        assert cred.name == "小红书扫码 (浏览器扫码号)"
        assert "0400_real_session" in (cred.cookie_str or "")

        # 2. HTTP fallback surfaces HTTP 406/471 as error instead of staying pending
        http_sess = await svc.start_session(name="406测试", http_client=client, prefer_browser=False)
        err_sess, err_cred = await svc.poll_session(http_sess.session_id, db_session, http_client=client)
        assert err_sess.status == "error"
        assert "406" in err_sess.message
        assert err_cred is None


@pytest.mark.asyncio
async def test_multi_topic_schedule_jobs_and_topic_deletion(
    api_client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One schedule job can bind to multiple topics for both crawl and report execution."""
    t1 = await api_client.post(
        "/api/v1/topics",
        json={
            "name": "多主题调度A",
            "platform": "xiaohongshu",
            "keywords": ["手冲咖啡"],
            "connector_mode": "fixture",
            "max_notes_per_run": 2,
            "schedule_cron": None,
            "schedule_interval_minutes": None,
            "report_schedule_cron": None,
            "enabled": True,
        },
    )
    t2 = await api_client.post(
        "/api/v1/topics",
        json={
            "name": "多主题调度B",
            "platform": "xiaohongshu",
            "keywords": ["露营"],
            "connector_mode": "fixture",
            "max_notes_per_run": 2,
            "schedule_cron": None,
            "schedule_interval_minutes": None,
            "report_schedule_cron": None,
            "enabled": True,
        },
    )
    assert t1.status_code == 201 and t2.status_code == 201
    t1_id = t1.json()["id"]
    t2_id = t2.json()["id"]

    crawl_res = await api_client.post(
        "/api/v1/schedules",
        json={
            "name": "双主题联合采集",
            "job_type": "crawl",
            "topic_ids": [t1_id, t2_id],
            "trigger_type": "cron",
            "cron_expr": "0 */6 * * *",
            "timezone": "Asia/Shanghai",
            "enabled": True,
        },
    )
    assert crawl_res.status_code == 201
    crawl_data = crawl_res.json()
    assert crawl_data["topic_ids"] == [t1_id, t2_id]
    assert crawl_data["topic_names"] == ["多主题调度A", "多主题调度B"]
    crawl_id = crawl_data["id"]

    # Filtering by second topic returns this multi-topic job
    filtered = await api_client.get(f"/api/v1/schedules?topic_id={t2_id}")
    assert filtered.status_code == 200
    assert any(j["id"] == crawl_id for j in filtered.json())

    # Both topics count this schedule
    topics_list = (await api_client.get("/api/v1/topics")).json()
    t1_row = next(t for t in topics_list if t["id"] == t1_id)
    t2_row = next(t for t in topics_list if t["id"] == t2_id)
    assert t1_row["schedule_count"] == 1
    assert t2_row["schedule_count"] == 1

    # Run multi-topic crawl
    run_crawl = await api_client.post(f"/api/v1/schedules/{crawl_id}/run")
    assert run_crawl.status_code == 200
    assert run_crawl.json()["job"]["last_status"] == "success"
    assert len(run_crawl.json()["detail"]["topic_results"]) == 2
    assert run_crawl.json()["detail"]["new_notes"] == 4

    # Create and run multi-topic report schedule
    monkeypatch.setenv("ALLOW_EXTRACTIVE_FALLBACK", "true")
    reset_settings_cache()
    rep_res = await api_client.post(
        "/api/v1/schedules",
        json={
            "name": "双主题联合报告",
            "job_type": "report",
            "topic_ids": [t1_id, t2_id],
            "trigger_type": "interval",
            "interval_minutes": 720,
            "report_days": 7,
            "enabled": True,
        },
    )
    assert rep_res.status_code == 201
    rep_id = rep_res.json()["id"]

    run_rep = await api_client.post(f"/api/v1/schedules/{rep_id}/run")
    assert run_rep.status_code == 200
    assert run_rep.json()["job"]["last_status"] == "success"
    assert len(run_rep.json()["detail"]["report_ids"]) == 2

    # Deleting t1 preserves the schedule for t2
    assert (await api_client.delete(f"/api/v1/topics/{t1_id}")).status_code == 200
    after_t1 = (await api_client.get(f"/api/v1/schedules?topic_id={t2_id}")).json()
    matched_crawl = next(j for j in after_t1 if j["id"] == crawl_id)
    assert matched_crawl["topic_ids"] == [t2_id]
    assert matched_crawl["topic_id"] == t2_id

    # Deleting t2 removes the now-empty schedule jobs
    assert (await api_client.delete(f"/api/v1/topics/{t2_id}")).status_code == 200
    remaining = (await db_session.execute(select(ScheduleJob).where(ScheduleJob.id.in_([crawl_id, rep_id])))).scalars().all()
    assert remaining == []
