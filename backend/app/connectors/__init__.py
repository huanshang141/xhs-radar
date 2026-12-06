"""Platform connectors and default registry."""

from app.connectors.mock_xhs import MockXiaohongshuConnector
from app.connectors.registry import ConnectorRegistry
from app.connectors.rss_stub import RssStubConnector
from app.connectors.xiaohongshu import XiaohongshuConnector

default_connector_registry = ConnectorRegistry()
default_connector_registry.register(
    ("xiaohongshu", "live_api"),
    XiaohongshuConnector,
    description="Live Xiaohongshu web API connector signed via xhshow",
)
default_connector_registry.register(
    ("xiaohongshu", "fixture"),
    MockXiaohongshuConnector,
    description="Deterministic offline Xiaohongshu fixture connector",
)
default_connector_registry.register(
    ("rss", "rss_stub"),
    RssStubConnector,
    description="Secondary RSS syndication stub proving multi-platform extensibility",
)

__all__ = [
    "ConnectorRegistry",
    "MockXiaohongshuConnector",
    "RssStubConnector",
    "XiaohongshuConnector",
    "default_connector_registry",
]
