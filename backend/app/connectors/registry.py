"""Connector registry for multi-platform discovery and mode dispatch."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.connectors.base import PlatformConnector


@dataclass(slots=True)
class RegisteredConnector:
    platform: str
    mode: str
    description: str
    factory: Callable[[], PlatformConnector]


class ConnectorRegistry:
    """Registry mapping (platform, mode) pairs to PlatformConnector factories."""

    def __init__(self) -> None:
        self._registry: dict[tuple[str, str], RegisteredConnector] = {}

    def register(
        self,
        key: tuple[str, str] | str,
        factory: Callable[[], PlatformConnector],
        *,
        mode: str = "live_api",
        description: str = "",
    ) -> None:
        if isinstance(key, tuple):
            platform, conn_mode = key
        else:
            platform, conn_mode = key, mode
        norm_key = (platform.strip().lower(), conn_mode.strip().lower())
        self._registry[norm_key] = RegisteredConnector(
            platform=norm_key[0],
            mode=norm_key[1],
            description=description,
            factory=factory,
        )

    def get(self, platform: str, mode: str = "live_api") -> PlatformConnector:
        norm_key = (platform.strip().lower(), mode.strip().lower())
        entry = self._registry.get(norm_key)
        if entry is None:
            raise KeyError(
                f"No connector registered for platform={platform!r}, mode={mode!r}"
            )
        return entry.factory()

    def list_connectors(self) -> list[dict[str, str]]:
        return [
            {
                "platform": entry.platform,
                "mode": entry.mode,
                "description": entry.description,
            }
            for entry in sorted(self._registry.values(), key=lambda e: (e.platform, e.mode))
        ]
