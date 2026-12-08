"""Platform connector abstractions and normalized data contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ConnectorError(Exception):
    """Base error raised by platform connectors."""


class ConnectorAuthError(ConnectorError):
    """Raised when platform credentials are missing, invalid, or expired."""


class ConnectorRateLimitError(ConnectorError):
    """Raised when the upstream platform triggers captcha, risk control, or rate limiting."""


class CredentialContext(BaseModel):
    cookie_str: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    auth_type: str = "cookie"
    raw_config: dict[str, Any] = Field(default_factory=dict)


class AuthHealthResult(BaseModel):
    valid: bool
    status: Literal["valid", "expired", "rate_limited", "unverified", "error"]
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class NormalizedNote(BaseModel):
    platform: str
    platform_note_id: str
    title: str = ""
    content: str = ""
    note_type: Literal["normal", "video"] = "normal"
    author_id: str | None = None
    author_name: str | None = None
    note_url: str
    xsec_token: str | None = None
    cover_url: str | None = None
    image_urls: list[str] = Field(default_factory=list)
    local_images: list[dict[str, Any]] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    published_at: datetime | None = None
    published_at_is_exact: bool = False
    likes: int = 0
    collects: int = 0
    comments: int = 0
    shares: int = 0
    matched_keyword: str = ""
    raw_payload: dict[str, Any] = Field(default_factory=dict)


class PlatformConnector(ABC):
    """Abstract base class for extensible multi-platform content connectors."""

    platform_name: str

    @abstractmethod
    async def verify_auth(self, credential: CredentialContext) -> AuthHealthResult:
        """Verify whether the provided credential is valid on the target platform."""

    @abstractmethod
    async def search_notes(
        self,
        keyword: str,
        limit: int,
        credential: CredentialContext,
        *,
        sort: str = "general",
    ) -> list[NormalizedNote]:
        """Search notes/posts by keyword up to `limit` items."""

    @abstractmethod
    async def fetch_note_detail(
        self,
        note_id: str,
        credential: CredentialContext,
        xsec_token: str | None = None,
    ) -> NormalizedNote | None:
        """Fetch full note content/metrics for a specific platform note ID."""

    async def fetch_note_comments(
        self,
        note_id: str,
        credential: CredentialContext,
        *,
        xsec_token: str | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """Optional hook to fetch top hot comments for a note."""
        return []
