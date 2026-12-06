"""Secondary RSS/Atom stub connector proving multi-platform extensibility."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from app.connectors.base import (
    AuthHealthResult,
    CredentialContext,
    NormalizedNote,
    PlatformConnector,
)


class RssStubConnector(PlatformConnector):
    """Stub RSS platform connector registered under (platform='rss', mode='rss_stub')."""

    platform_name = "rss"

    async def verify_auth(self, credential: CredentialContext) -> AuthHealthResult:
        return AuthHealthResult(
            valid=True,
            status="valid",
            message="RSS feed stub requires no authentication",
            details={"mode": "rss_stub"},
        )

    async def search_notes(
        self,
        keyword: str,
        limit: int,
        credential: CredentialContext,
        *,
        sort: str = "general",
    ) -> list[NormalizedNote]:
        now = datetime.now(UTC)
        items: list[NormalizedNote] = []
        count = min(max(limit, 1), 2)
        for idx in range(count):
            digest = hashlib.sha1(f"rss:{keyword}:{idx}".encode()).hexdigest()[:16]
            item_id = f"rss_{digest}"
            items.append(
                NormalizedNote(
                    platform=self.platform_name,
                    platform_note_id=item_id,
                    title=f"[RSS Digest] {keyword} Weekly Brief #{idx + 1}",
                    content=f"Syndicated summary entry covering {keyword} updates and ecosystem releases.",
                    note_type="normal",
                    author_id="rss_publisher",
                    author_name="Tech Feed Syndicator",
                    note_url=f"https://example.com/rss/{item_id}",
                    tags=["rss", keyword],
                    published_at=now - timedelta(hours=12 * (idx + 1)),
                    likes=40 + idx * 15,
                    collects=25 + idx * 10,
                    comments=5 + idx * 3,
                    shares=8 + idx * 2,
                    matched_keyword=keyword,
                    raw_payload={"source": "rss_stub"},
                )
            )
        return items

    async def fetch_note_detail(
        self,
        note_id: str,
        credential: CredentialContext,
        xsec_token: str | None = None,
    ) -> NormalizedNote | None:
        return NormalizedNote(
            platform=self.platform_name,
            platform_note_id=note_id,
            title=f"[RSS Item] {note_id}",
            content="Detailed syndicated RSS entry body.",
            note_type="normal",
            author_id="rss_publisher",
            author_name="Tech Feed Syndicator",
            note_url=f"https://example.com/rss/{note_id}",
            tags=["rss"],
            published_at=datetime.now(UTC),
            likes=42,
            collects=20,
            comments=4,
            shares=5,
            raw_payload={"source": "rss_stub_detail"},
        )
