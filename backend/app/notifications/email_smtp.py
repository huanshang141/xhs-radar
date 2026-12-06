"""SMTP Email notification channel with multipart plain-text + HTML delivery."""

from __future__ import annotations

import asyncio
import html
import smtplib
import ssl
from email.message import EmailMessage
from typing import Any

from app.notifications.base import NotificationChannelAdapter, NotificationPayload

IMPLICIT_SSL_PORTS = frozenset({465, 994})


def _resolve_smtp_security(config: dict[str, Any]) -> tuple[int, bool, bool]:
    port = int(config.get("port") or 587)
    raw_use_ssl = config.get("use_ssl")
    use_ssl = port in IMPLICIT_SSL_PORTS if raw_use_ssl is None else bool(raw_use_ssl)
    use_tls = False if use_ssl else bool(config.get("use_tls", True))
    return port, use_ssl, use_tls


def _build_html_body(payload: NotificationPayload) -> str:
    summary_html = html.escape(payload.summary_markdown).replace("\n", "<br>")
    links_html = "".join(
        f'<li><a href="{html.escape(item.get("url", "#"))}">'
        f'{html.escape(item.get("title") or item.get("url", "Note"))}</a></li>'
        for item in payload.note_links
    )
    return (
        "<html><body style=\"font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; color: #0F172A;\">"
        f"<h2>{html.escape(payload.title)}</h2>"
        f"<div style=\"line-height:1.6;\">{summary_html}</div>"
        + (f"<h3>Note Links</h3><ul>{links_html}</ul>" if links_html else "")
        + "</body></html>"
    )


def _send_smtp_sync(msg: EmailMessage, config: dict[str, Any]) -> None:
    host = str(config.get("host") or "").strip()
    port, use_ssl, use_tls = _resolve_smtp_security(config)
    username = str(config.get("username") or "").strip()
    password = str(config.get("password") or "")
    timeout = float(config.get("timeout", 15.0))

    if not host:
        raise ValueError("SMTP host is required")

    context = ssl.create_default_context()
    try:
        if use_ssl:
            with smtplib.SMTP_SSL(
                host=host,
                port=port,
                timeout=timeout,
                context=context,
            ) as server:
                server.ehlo()
                if username:
                    server.login(username, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host=host, port=port, timeout=timeout) as server:
                server.ehlo()
                if use_tls:
                    try:
                        server.starttls(context=context)
                        server.ehlo()
                    except smtplib.SMTPNotSupportedError:
                        pass
                if username:
                    server.login(username, password)
                server.send_message(msg)
    except smtplib.SMTPServerDisconnected as exc:
        if not use_ssl and "timed out" in str(exc).lower():
            raise RuntimeError(
                f"SMTP 连接超时断开（{host}:{port}）：{exc}。"
                "该端口可能需要启用 SSL/TLS 隐式加密（如 163 / QQ 邮箱推荐使用 465 端口并选择 SSL/TLS）。"
            ) from exc
        raise
    except TimeoutError as exc:
        if "handshake" in str(exc).lower():
            raise RuntimeError(
                f"SMTP TLS 握手超时（{host}:{port}）：{exc}。"
                "请确认端口与加密方式匹配，或检查本机网络/代理/虚拟网卡 MTU 设置。"
            ) from exc
        raise


class EmailSmtpChannel(NotificationChannelAdapter):
    """Delivers multipart plain-text + HTML emails via smtplib in a worker thread."""

    channel_type = "email_smtp"

    async def send(
        self,
        payload: NotificationPayload,
        config: dict[str, Any],
        *,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        from_addr = str(config.get("from_addr") or config.get("username") or "").strip()
        raw_to = config.get("to_addrs") or []
        if isinstance(raw_to, str):
            to_addrs = [addr.strip() for addr in raw_to.split(",") if addr.strip()]
        else:
            to_addrs = [str(addr).strip() for addr in raw_to if str(addr).strip()]

        if not to_addrs:
            raise ValueError("SMTP config requires at least one recipient in `to_addrs`")
        if not from_addr:
            from_addr = "xhs-radar@localhost"

        msg = EmailMessage()
        msg["Subject"] = payload.title
        msg["From"] = from_addr
        msg["To"] = ", ".join(to_addrs)
        msg.set_content(payload.summary_markdown)
        msg.add_alternative(_build_html_body(payload), subtype="html")

        port, use_ssl, use_tls = _resolve_smtp_security(config)
        preview = {
            "subject": payload.title,
            "from_addr": from_addr,
            "to_addrs": to_addrs,
            "host": config.get("host"),
            "port": port,
            "use_ssl": use_ssl,
            "use_tls": use_tls,
            "note_link_count": len(payload.note_links),
        }

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "channel_type": self.channel_type,
                "preview": preview,
            }

        await asyncio.to_thread(_send_smtp_sync, msg, config)
        return {
            "ok": True,
            "dry_run": False,
            "channel_type": self.channel_type,
            "preview": preview,
        }
