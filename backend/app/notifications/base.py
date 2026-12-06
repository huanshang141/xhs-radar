"""Base notification payload and channel contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class NotificationPayload(BaseModel):
    report_id: int
    title: str
    summary_markdown: str
    structured_json: dict[str, Any] = Field(default_factory=dict)
    note_links: list[dict[str, str]] = Field(default_factory=list)
    created_at: datetime


class NotificationChannelAdapter(ABC):
    """Abstract push notification channel."""

    channel_type: str

    @abstractmethod
    async def send(
        self,
        payload: NotificationPayload,
        config: dict[str, Any],
        *,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Deliver notification or generate dry-run preview."""
