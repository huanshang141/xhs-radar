"""Notification channel registry."""

from __future__ import annotations

from collections.abc import Callable

from app.notifications.base import NotificationChannelAdapter
from app.notifications.email_smtp import EmailSmtpChannel
from app.notifications.webhook import WebhookChannel


class NotificationRegistry:
    """Registry mapping channel_type to NotificationChannelAdapter factories."""

    def __init__(self) -> None:
        self._channels: dict[str, Callable[[], NotificationChannelAdapter]] = {}

    def register(
        self,
        channel_type: str,
        factory: Callable[[], NotificationChannelAdapter],
    ) -> None:
        self._channels[channel_type.strip().lower()] = factory

    def get(self, channel_type: str) -> NotificationChannelAdapter:
        key = channel_type.strip().lower()
        factory = self._channels.get(key)
        if factory is None:
            raise KeyError(f"Unsupported notification channel_type: {channel_type!r}")
        return factory()

    def list_channels(self) -> list[str]:
        return sorted(self._channels.keys())


notification_registry = NotificationRegistry()
notification_registry.register("email_smtp", EmailSmtpChannel)
notification_registry.register("webhook", WebhookChannel)
