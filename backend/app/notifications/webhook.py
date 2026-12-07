"""Webhook notification channel supporting generic, Feishu, DingTalk, WeCom, and Slack."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
import urllib.parse
from typing import Any

import httpx

from app.models.schemas import redact_sensitive_text
from app.notifications.base import NotificationChannelAdapter, NotificationPayload
from app.notifications.html_renderer import to_beijing_dt


def build_webhook_body(
    payload: NotificationPayload,
    webhook_format: str | None,
) -> dict[str, Any]:
    fmt = (webhook_format or "generic").strip().lower()
    links_md = "\n".join(
        f"- [{item.get('title') or item.get('url', 'Note')}]({item.get('url', '')})"
        for item in payload.note_links[:10]
    )
    condensed_md = payload.summary_markdown[:3000]

    if fmt == "feishu":
        return {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "title": {"tag": "plain_text", "content": payload.title},
                    "template": "red",
                },
                "elements": [
                    {
                        "tag": "markdown",
                        "content": condensed_md,
                    }
                ],
            },
        }
    if fmt == "dingtalk":
        text_body = f"### {payload.title}\n\n{condensed_md}"
        if links_md and links_md not in condensed_md:
            text_body += f"\n\n{links_md}"
        return {
            "msgtype": "markdown",
            "markdown": {
                "title": payload.title,
                "text": text_body,
            },
        }
    if fmt == "wecom":
        return {
            "msgtype": "markdown",
            "markdown": {
                "content": f"### {payload.title}\n{condensed_md}",
            },
        }
    if fmt == "slack":
        return {
            "text": f"*{payload.title}*\n{condensed_md}",
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": payload.title[:150]},
                },
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": condensed_md[:2900]},
                },
            ],
        }

    # Default: generic JSON envelope
    return {
        "report_id": payload.report_id,
        "title": payload.title,
        "summary_markdown": payload.summary_markdown,
        "structured_json": payload.structured_json,
        "note_links": payload.note_links,
        "created_at": to_beijing_dt(payload.created_at).isoformat(),
    }


def sign_dingtalk_url(url: str, secret: str) -> str:
    timestamp = str(round(time.time() * 1000))
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(
        secret.encode("utf-8"),
        string_to_sign.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}timestamp={timestamp}&sign={sign}"


class WebhookChannel(NotificationChannelAdapter):
    """HTTP webhook dispatcher supporting generic/Feishu/DingTalk/WeCom/Slack payloads."""

    channel_type = "webhook"

    def __init__(self, http_client: httpx.AsyncClient | None = None) -> None:
        self._external_client = http_client

    async def send(
        self,
        payload: NotificationPayload,
        config: dict[str, Any],
        *,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        url = str(config.get("url") or "").strip()
        if not url and not dry_run:
            raise ValueError("Webhook config requires `url`")

        webhook_format = str(config.get("webhook_format") or "generic").strip().lower()
        body = build_webhook_body(payload, webhook_format)
        secret = str(config.get("secret") or "").strip()

        target_url = url
        if webhook_format == "dingtalk" and secret and target_url:
            target_url = sign_dingtalk_url(target_url, secret)

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if isinstance(config.get("headers"), dict):
            for hk, hv in config["headers"].items():
                headers[str(hk)] = str(hv)

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "channel_type": self.channel_type,
                "webhook_format": webhook_format,
                "preview": body,
            }

        try:
            if self._external_client is not None:
                resp = await self._external_client.post(target_url, json=body, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.post(target_url, json=body, headers=headers)

            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(redact_sensitive_text(str(exc))) from exc
        return {
            "ok": True,
            "dry_run": False,
            "channel_type": self.channel_type,
            "webhook_format": webhook_format,
            "status_code": resp.status_code,
            "response_excerpt": resp.text[:300],
            "preview": body,
        }
