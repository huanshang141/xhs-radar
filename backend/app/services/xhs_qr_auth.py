"""Xiaohongshu QR code login service using headless Playwright (with HTTP fallback)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import httpx
import segno
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from xhshow import SessionManager, Xhshow

from app.config import get_settings
from app.connectors.base import CredentialContext
from app.connectors.xiaohongshu import DEFAULT_USER_AGENT, EDITH_BASE_URL, XiaohongshuConnector
from app.models.entities import PlatformCredential

QR_TTL_SECONDS = 180
MAX_ACTIVE_QR_SESSIONS = 32
QR_PRUNE_AFTER_SECONDS = 300
BROWSER_READY_TIMEOUT_SECONDS = 30.0

logger = logging.getLogger(__name__)


def _resolve_browser_worker() -> tuple[str, Path, Path] | None:
    """Locate a Linux Node.js binary, the QR browser worker script, and Playwright frontend dir."""
    backend_dir = Path(__file__).resolve().parents[2]
    repo_root = backend_dir.parent
    worker_script = backend_dir / "scripts" / "xhs_qr_browser_worker.mjs"
    frontend_dir = repo_root / "frontend"

    if not worker_script.is_file() or not (frontend_dir / "node_modules" / "playwright").exists():
        return None

    node_candidates: list[str] = []
    which_node = shutil.which("node")
    if which_node and not which_node.startswith("/mnt/"):
        node_candidates.append(which_node)

    nvm_nodes = sorted(
        Path.home().glob(".nvm/versions/node/*/bin/node"),
        reverse=True,
    )
    for cand in nvm_nodes:
        node_candidates.append(str(cand))

    for sys_node in ("/usr/local/bin/node", "/usr/bin/node"):
        node_candidates.append(sys_node)

    for cand_str in node_candidates:
        cand_path = Path(cand_str)
        if cand_path.is_file() and not cand_str.startswith("/mnt/"):
            return cand_str, worker_script, frontend_dir

    return None


@dataclass
class XhsQrSession:
    session_id: str
    credential_name: str
    qr_id: str
    code: str
    qr_url: str
    qr_image_data_url: str
    cookies: dict[str, str]
    xhshow_session: SessionManager
    mode: Literal["browser", "http"] = "http"
    status: Literal["pending", "scanned", "confirmed", "expired", "error"] = "pending"
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime = field(
        default_factory=lambda: datetime.now(UTC) + timedelta(seconds=QR_TTL_SECONDS)
    )
    credential_id: int | None = None
    nickname: str | None = None
    message: str = "请使用小红书 App 扫描二维码"
    guest_web_session: str | None = None
    user_agent: str = DEFAULT_USER_AGENT
    process: asyncio.subprocess.Process | None = None
    reader_task: asyncio.Task[Any] | None = None
    pending_confirmed: dict[str, Any] | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def expires_in_seconds(self) -> int:
        if self.status in ("confirmed", "expired", "error"):
            return 0
        rem = int((self.expires_at - datetime.now(UTC)).total_seconds())
        return max(rem, 0)


class XhsQrAuthService:
    """Manages short-lived Xiaohongshu QR code login sessions in memory."""

    def __init__(self) -> None:
        self._sessions: dict[str, XhsQrSession] = {}
        self._signer = Xhshow()

    def _terminate_session_process(self, sess: XhsQrSession) -> None:
        if sess.reader_task is not None and not sess.reader_task.done():
            current = asyncio.current_task()
            if sess.reader_task is not current:
                sess.reader_task.cancel()
        sess.reader_task = None

        proc = sess.process
        sess.process = None
        if proc is not None:
            if proc.stdin is not None:
                with contextlib.suppress(Exception):
                    proc.stdin.close()
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError, Exception):
                    proc.terminate()

    def _prune_sessions(self) -> None:
        now = datetime.now(UTC)
        expired_keys = [
            sid
            for sid, sess in self._sessions.items()
            if (now - sess.created_at).total_seconds() > QR_PRUNE_AFTER_SECONDS
        ]
        for sid in expired_keys:
            removed = self._sessions.pop(sid, None)
            if removed is not None:
                self._terminate_session_process(removed)
        while len(self._sessions) >= MAX_ACTIVE_QR_SESSIONS:
            oldest_key = next(iter(self._sessions))
            removed = self._sessions.pop(oldest_key, None)
            if removed is not None:
                self._terminate_session_process(removed)

    def _cookie_header(self, cookies: dict[str, str]) -> str:
        return "; ".join(f"{k}={v}" for k, v in cookies.items() if k and v is not None)

    def _base_headers(self, cookies: dict[str, str], *, is_post: bool = False) -> dict[str, str]:
        headers = {
            "user-agent": DEFAULT_USER_AGENT,
            "accept": "application/json, text/plain, */*",
            "accept-language": "zh-CN,zh;q=0.9,en;q=0.8",
            "origin": "https://www.xiaohongshu.com",
            "referer": "https://www.xiaohongshu.com/",
            "cookie": self._cookie_header(cookies),
        }
        if is_post:
            headers["content-type"] = "application/json;charset=UTF-8"
        return headers

    def get_session(self, session_id: str) -> XhsQrSession | None:
        return self._sessions.get(session_id)

    def cancel_session(self, session_id: str) -> None:
        sess = self._sessions.pop(session_id, None)
        if sess is not None:
            self._terminate_session_process(sess)

    async def shutdown(self) -> None:
        """Terminate all active QR browser sessions on application shutdown."""
        for sid in list(self._sessions.keys()):
            self.cancel_session(sid)

    async def _consume_browser_events(self, sess: XhsQrSession) -> None:
        proc = sess.process
        if proc is None or proc.stdout is None:
            return
        try:
            while True:
                raw_line = await proc.stdout.readline()
                if not raw_line:
                    break
                text = raw_line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    evt = json.loads(text)
                except json.JSONDecodeError:
                    continue

                ev_type = evt.get("event")
                if ev_type == "log":
                    logger.info(
                        "XHS QR browser log session=%s api=%s http=%s success=%s code=%s",
                        sess.session_id[:8],
                        evt.get("api"),
                        evt.get("http_status"),
                        evt.get("success"),
                        evt.get("code"),
                    )
                elif ev_type == "status":
                    next_status = evt.get("status")
                    if next_status in ("pending", "scanned", "expired", "error"):
                        sess.status = next_status
                    if evt.get("message"):
                        sess.message = str(evt["message"])
                    logger.info(
                        "XHS QR browser status session=%s status=%s code_status=%r msg=%s",
                        sess.session_id[:8],
                        sess.status,
                        evt.get("code_status"),
                        sess.message,
                    )
                elif ev_type == "confirmed":
                    sess.pending_confirmed = {
                        "cookie_str": str(evt.get("cookie_str") or ""),
                        "nickname": evt.get("nickname"),
                        "user_id": evt.get("user_id"),
                        "user_agent": str(evt.get("user_agent") or DEFAULT_USER_AGENT),
                    }
                    sess.status = "scanned"
                    sess.message = "手机端已确认，正在保存小红书凭据..."
                    logger.info(
                        "XHS QR browser confirmed session=%s source=%s cookie_keys=%s",
                        sess.session_id[:8],
                        evt.get("source"),
                        evt.get("cookie_keys"),
                    )
                    break
                elif ev_type == "error":
                    sess.status = "error"
                    sess.message = str(evt.get("message") or "扫码会话异常，请刷新重试")
                    logger.warning(
                        "XHS QR browser error session=%s msg=%s",
                        sess.session_id[:8],
                        sess.message,
                    )
                    break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("XHS QR browser reader failed for %s: %s", sess.session_id[:8], exc)

    async def _start_browser_session(
        self,
        *,
        name: str | None,
        worker_info: tuple[str, Path, Path],
    ) -> XhsQrSession:
        node_bin, worker_script, frontend_dir = worker_info
        proc = await asyncio.create_subprocess_exec(
            node_bin,
            str(worker_script),
            cwd=str(frontend_dir),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        async def _wait_ready() -> dict[str, Any]:
            assert proc.stdout is not None
            while True:
                line = await proc.stdout.readline()
                if not line:
                    err_txt = ""
                    if proc.stderr is not None:
                        with contextlib.suppress(Exception):
                            err_txt = (await proc.stderr.read()).decode("utf-8", errors="replace").strip()
                    raise RuntimeError(err_txt or "浏览器扫码进程意外退出")
                txt = line.decode("utf-8", errors="replace").strip()
                if not txt:
                    continue
                try:
                    evt = json.loads(txt)
                except json.JSONDecodeError:
                    continue
                if evt.get("event") == "ready":
                    return evt
                if evt.get("event") == "error":
                    raise RuntimeError(str(evt.get("message") or "无法启动浏览器扫码会话"))

        try:
            ready_evt = await asyncio.wait_for(_wait_ready(), timeout=BROWSER_READY_TIMEOUT_SECONDS)
        except Exception:
            if proc.stdin is not None:
                with contextlib.suppress(Exception):
                    proc.stdin.close()
            if proc.returncode is None:
                with contextlib.suppress(Exception):
                    proc.terminate()
            raise

        qr_img = str(ready_evt.get("qr_image_data_url") or "").strip()
        if not qr_img.startswith("data:image/"):
            if proc.returncode is None:
                with contextlib.suppress(Exception):
                    proc.terminate()
            raise RuntimeError("未能获取有效的登录二维码图片")

        now = datetime.now(UTC)
        sess = XhsQrSession(
            session_id=uuid4().hex,
            credential_name=(name or "").strip() or "小红书扫码会话",
            qr_id="browser",
            code="browser",
            qr_url="",
            qr_image_data_url=qr_img,
            cookies={},
            xhshow_session=SessionManager(),
            mode="browser",
            status="pending",
            created_at=now,
            expires_at=now + timedelta(seconds=QR_TTL_SECONDS),
            message="请使用小红书 App 扫描二维码",
            guest_web_session=ready_evt.get("guest_web_session"),
            process=proc,
        )
        sess.reader_task = asyncio.create_task(self._consume_browser_events(sess))
        self._sessions[sess.session_id] = sess
        logger.info("XHS QR browser session started id=%s", sess.session_id[:8])
        return sess

    async def start_session(
        self,
        *,
        name: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        prefer_browser: bool = True,
    ) -> XhsQrSession:
        self._prune_sessions()

        if http_client is None and prefer_browser:
            worker_info = _resolve_browser_worker()
            if worker_info is not None:
                try:
                    return await self._start_browser_session(name=name, worker_info=worker_info)
                except Exception as exc:
                    logger.warning(
                        "XHS QR browser session startup failed, falling back to HTTP: %s",
                        exc,
                    )

        timeout = get_settings().HTTP_TIMEOUT_SECONDS
        session_mgr = SessionManager()
        a1 = self._signer.generate_a1()
        web_id = self._signer.generate_web_id(a1)
        cookies: dict[str, str] = {"a1": a1, "webId": web_id}

        async def _run(client: httpx.AsyncClient) -> tuple[str, str, str, dict[str, str]]:
            explore_resp = await client.get(
                "https://www.xiaohongshu.com/explore",
                headers={
                    "user-agent": DEFAULT_USER_AGENT,
                    "accept-language": "zh-CN,zh;q=0.9,en;q=0.8",
                },
            )
            for ck, cv in explore_resp.cookies.items():
                cookies[ck] = cv
            cookies.setdefault("a1", a1)
            cookies.setdefault("webId", web_id)

            uri_act = "/api/sns/web/v1/login/activate"
            sig_act = self._signer.sign_headers_post(
                uri=uri_act,
                cookies=cookies,
                payload={},
                session=session_mgr,
            )
            h_act = {**self._base_headers(cookies, is_post=True), **sig_act}
            act_resp = await client.post(
                f"{EDITH_BASE_URL}{uri_act}",
                content=self._signer.build_json_body({}).encode("utf-8"),
                headers=h_act,
            )
            for ck, cv in act_resp.cookies.items():
                cookies[ck] = cv
            try:
                act_data = (act_resp.json() or {}).get("data") or {}
                if (
                    isinstance(act_data, dict)
                    and act_data.get("session")
                    and "web_session" not in cookies
                ):
                    cookies["web_session"] = str(act_data["session"])
            except Exception:
                pass

            uri_qr = "/api/sns/web/v1/login/qrcode/create"
            payload = {"qr_type": 1}
            sig_qr = self._signer.sign_headers_post(
                uri=uri_qr,
                cookies=cookies,
                payload=payload,
                session=session_mgr,
            )
            h_qr = {**self._base_headers(cookies, is_post=True), **sig_qr}
            qr_resp = await client.post(
                f"{EDITH_BASE_URL}{uri_qr}",
                content=self._signer.build_json_body(payload).encode("utf-8"),
                headers=h_qr,
            )
            for ck, cv in qr_resp.cookies.items():
                cookies[ck] = cv

            qr_json = qr_resp.json() if qr_resp.content else {}
            if not isinstance(qr_json, dict) or not qr_json.get("success"):
                msg = (
                    qr_json.get("msg") if isinstance(qr_json, dict) else None
                ) or f"HTTP {qr_resp.status_code}"
                raise RuntimeError(f"创建小红书登录二维码失败：{msg}")

            qr_data = qr_json.get("data") or {}
            qr_id = str(qr_data.get("qr_id") or "").strip()
            code = str(qr_data.get("code") or "").strip()
            qr_url = str(qr_data.get("url") or "").strip()
            if not qr_id or not code or not qr_url:
                raise RuntimeError("小红书二维码接口返回缺少 qr_id/code/url 字段")
            return qr_id, code, qr_url, cookies

        if http_client is not None:
            qr_id, code, qr_url, cookies = await _run(http_client)
        else:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                qr_id, code, qr_url, cookies = await _run(client)

        qr_svg_uri = segno.make(qr_url).svg_data_uri(scale=6, border=2)
        now = datetime.now(UTC)
        sess = XhsQrSession(
            session_id=uuid4().hex,
            credential_name=(name or "").strip() or "小红书扫码会话",
            qr_id=qr_id,
            code=code,
            qr_url=qr_url,
            qr_image_data_url=qr_svg_uri,
            cookies=cookies,
            xhshow_session=session_mgr,
            mode="http",
            status="pending",
            created_at=now,
            expires_at=now + timedelta(seconds=QR_TTL_SECONDS),
            message="请使用小红书 App 扫描二维码",
            guest_web_session=cookies.get("web_session"),
        )
        self._sessions[sess.session_id] = sess
        return sess

    async def _finalize_confirmed_credential(
        self,
        sess: XhsQrSession,
        cookie_str: str,
        db_session: AsyncSession,
        *,
        nickname_hint: str | None = None,
        user_agent: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> tuple[XhsQrSession, PlatformCredential]:
        stored_headers = {
            "user-agent": user_agent or sess.user_agent or DEFAULT_USER_AGENT,
            "origin": "https://www.xiaohongshu.com",
            "referer": "https://www.xiaohongshu.com/",
        }
        connector = XiaohongshuConnector(http_client=http_client)
        nickname = nickname_hint.strip() if isinstance(nickname_hint, str) and nickname_hint.strip() else None
        try:
            verify_res = await connector.verify_auth(
                CredentialContext(
                    cookie_str=cookie_str,
                    headers=stored_headers,
                    auth_type="qr_login",
                )
            )
            if verify_res.details.get("nickname"):
                nickname = str(verify_res.details.get("nickname")).strip() or nickname
            cred_valid = bool(verify_res.valid)
            cred_status = verify_res.status if verify_res.valid else "unverified"
            cred_error = None if verify_res.valid else verify_res.message
        except Exception as exc:
            logger.warning("XHS QR verify_auth error for session=%s: %s", sess.session_id[:8], exc)
            cred_valid = False
            cred_status = "unverified"
            cred_error = str(exc)

        final_name = sess.credential_name
        if nickname and final_name == "小红书扫码会话":
            final_name = f"小红书扫码 ({nickname})"

        await db_session.execute(
            update(PlatformCredential)
            .where(PlatformCredential.platform == "xiaohongshu")
            .values(is_active=False)
        )
        now = datetime.now(UTC)
        cred = PlatformCredential(
            name=final_name,
            platform="xiaohongshu",
            auth_type="qr_login",
            cookie_str=cookie_str,
            headers_json=stored_headers,
            is_active=True,
            status=cred_status,
            last_verified_at=now if cred_valid else None,
            last_error=cred_error,
            created_at=now,
            updated_at=now,
        )
        db_session.add(cred)
        await db_session.commit()
        await db_session.refresh(cred)

        sess.status = "confirmed"
        sess.credential_id = cred.id
        sess.nickname = nickname
        sess.message = (
            f"扫码登录成功（{nickname}），已自动保存并启用"
            if nickname
            else "扫码登录成功，凭据已自动保存并启用"
        )
        sess.cookies = {}
        sess.pending_confirmed = None
        self._terminate_session_process(sess)
        return sess, cred

    async def poll_session(
        self,
        session_id: str,
        db_session: AsyncSession,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> tuple[XhsQrSession, PlatformCredential | None]:
        sess = self._sessions.get(session_id)
        if sess is None:
            raise LookupError(f"QR login session {session_id} not found or expired")

        async with sess.lock:
            if sess.status == "confirmed":
                cred = (
                    await db_session.get(PlatformCredential, sess.credential_id)
                    if sess.credential_id is not None
                    else None
                )
                return sess, cred

            if sess.mode == "browser":
                if sess.pending_confirmed is not None:
                    payload = sess.pending_confirmed
                    return await self._finalize_confirmed_credential(
                        sess,
                        str(payload["cookie_str"]),
                        db_session,
                        nickname_hint=payload.get("nickname"),
                        user_agent=payload.get("user_agent"),
                        http_client=http_client,
                    )

                if sess.status in ("expired", "error"):
                    self._terminate_session_process(sess)
                    return sess, None

                if datetime.now(UTC) >= sess.expires_at:
                    sess.status = "expired"
                    sess.message = "二维码已过期，请点击刷新重新生成"
                    self._terminate_session_process(sess)
                    return sess, None

                if sess.process is not None and sess.process.returncode is not None:
                    sess.status = "error"
                    if not sess.message or sess.message == "请使用小红书 App 扫描二维码":
                        sess.message = "扫码会话已断开，请点击刷新重试"
                    self._terminate_session_process(sess)
                    return sess, None

                return sess, None

            # HTTP fallback mode
            if sess.status in ("expired", "error"):
                return sess, None

            if datetime.now(UTC) >= sess.expires_at:
                sess.status = "expired"
                sess.message = "二维码已过期，请点击刷新重新生成"
                return sess, None

            uri_st = "/api/sns/web/v1/login/qrcode/status"
            params = {"qr_id": sess.qr_id, "code": sess.code}
            sig_st = self._signer.sign_headers_get(
                uri=uri_st,
                cookies=sess.cookies,
                params=params,
                session=sess.xhshow_session,
            )
            headers = {**self._base_headers(sess.cookies, is_post=False), **sig_st}
            url = self._signer.build_url(f"{EDITH_BASE_URL}{uri_st}", params)

            timeout = get_settings().HTTP_TIMEOUT_SECONDS
            if http_client is not None:
                resp = await http_client.get(url, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                    resp = await client.get(url, headers=headers)

            prev_web_session = sess.cookies.get("web_session")
            for ck, cv in resp.cookies.items():
                sess.cookies[ck] = cv

            if resp.status_code in (406, 461, 471):
                logger.warning(
                    "XHS QR HTTP poll blocked session=%s http=%s",
                    session_id[:8],
                    resp.status_code,
                )
                sess.status = "error"
                sess.message = f"小红书接口返回风控拦截（HTTP {resp.status_code}），请刷新重试或使用手动导入 cURL"
                return sess, None

            data_json: dict[str, Any] = resp.json() if resp.content else {}
            if not isinstance(data_json, dict):
                data_json = {}

            if data_json.get("success") is False and data_json.get("code") in (-100, 300011, 300012):
                sess.status = "expired"
                sess.message = str(data_json.get("msg") or "二维码已过期，请刷新后重试")
                return sess, None

            payload = data_json.get("data") or {}
            if not isinstance(payload, dict):
                payload = {}

            raw_code_status = payload.get("code_status")
            code_status: int | None = None
            if isinstance(raw_code_status, bool):
                code_status = None
            elif isinstance(raw_code_status, int):
                code_status = raw_code_status
            elif isinstance(raw_code_status, str) and raw_code_status.strip().lstrip("-").isdigit():
                code_status = int(raw_code_status.strip())

            logger.info(
                "XHS QR poll session=%s http=%s api_code=%r success=%r code_status=%r data_keys=%s set_cookie_keys=%s",
                session_id[:8],
                resp.status_code,
                data_json.get("code"),
                data_json.get("success"),
                code_status,
                sorted(payload.keys()),
                sorted(resp.cookies.keys()),
            )

            login_info = (
                payload.get("login_info") if isinstance(payload.get("login_info"), dict) else {}
            )
            new_cookie_session = resp.cookies.get("web_session")
            has_new_cookie_session = bool(
                new_cookie_session
                and new_cookie_session != sess.guest_web_session
                and new_cookie_session != prev_web_session
            )
            has_login_info_session = bool(login_info.get("session") or payload.get("session"))
            is_confirmed = (code_status == 2) or has_login_info_session or has_new_cookie_session

            if is_confirmed:
                session_val = login_info.get("session") or payload.get("session")
                if session_val:
                    sess.cookies["web_session"] = str(session_val)
                if login_info.get("secure_session"):
                    sess.cookies.setdefault("id_token", str(login_info["secure_session"]))
                if login_info.get("user_id"):
                    sess.cookies["x-user-id-creator.xiaohongshu.com"] = str(login_info["user_id"])

                cookie_str = self._cookie_header(sess.cookies)
                return await self._finalize_confirmed_credential(
                    sess,
                    cookie_str,
                    db_session,
                    http_client=http_client,
                )

            if code_status == 0:
                sess.status = "pending"
                sess.message = "等待小红书 App 扫码..."
                return sess, None
            if code_status == 1:
                sess.status = "scanned"
                sess.message = "已扫码，请在手机端点击确认登录"
                return sess, None
            if code_status in (3, -1):
                sess.status = "expired"
                sess.message = "二维码已过期，请点击刷新重新生成"
                return sess, None
            if code_status == 4:
                sess.status = "error"
                sess.message = "扫码授权已取消或触发风控校验，请点击刷新重试"
                return sess, None

            sess.message = (
                f"正在等待小红书确认（状态码：{code_status}）"
                if code_status is not None
                else "正在等待小红书确认..."
            )
            return sess, None


xhs_qr_auth_service = XhsQrAuthService()
