"""SMTP Email notification channel with multipart plain-text + HTML delivery."""

from __future__ import annotations

import asyncio
import html
import smtplib
from email.message import EmailMessage
from typing import Any

from app.notifications.base import NotificationChannelAdapter, NotificationPayload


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
    port = int(config.get("port") or 587)
    username = str(config.get("username") or "").strip()
    password = str(config.get("password") or "")
    use_tls = bool(config.get("use_tls", True))
    use_ssl = bool(config.get("use_ssl", False))
    timeout = float(config.get("timeout", 15.0))

    if not host:
        raise ValueError("SMTP host is required")

    if use_ssl:
        with smtplib.SMTP_SSL(host=host, port=port, timeout=timeout) as server:
            if username:
                server.login(username, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host=host, port=port, timeout=timeout) as server:
            server.ehlo()
            if use_tls:
                try:
                    server.starttls()
                    server.ehlo()
                except smtplib.SMTPNotSupportedError:
                    pass
            if username:
                server.login(username, password)
            server.send_message(msg)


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

        preview = {
            "subject": payload.title,
            "from_addr": from_addr,
            "to_addrs": to_addrs,
            "host": config.get("host"),
            "port": int(config.get("port") or 587),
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
