"""Deterministic fixture Xiaohongshu connector for testing and offline demos."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from app.connectors.base import (
    AuthHealthResult,
    CredentialContext,
    NormalizedNote,
    PlatformConnector,
)


class MockXiaohongshuConnector(PlatformConnector):
    """Deterministic mock connector simulating Xiaohongshu search & engagement growth."""

    platform_name = "xiaohongshu"

    def __init__(self) -> None:
        self._call_counter = 0

    async def verify_auth(self, credential: CredentialContext) -> AuthHealthResult:
        return AuthHealthResult(
            valid=True,
            status="valid",
            message="Fixture connector auth verified (offline mode)",
            details={"mode": "fixture", "has_cookie": bool(credential.cookie_str)},
        )

    async def search_notes(
        self,
        keyword: str,
        limit: int,
        credential: CredentialContext,
        *,
        sort: str = "general",
    ) -> list[NormalizedNote]:
        self._call_counter += 1
        now = datetime.now(UTC)
        seed_bytes = hashlib.sha256(keyword.encode("utf-8")).digest()
        base_seed = int.from_bytes(seed_bytes[:4], "big")

        templates = [
            (
                f"{keyword} 实战避坑指南：30天真实体验分享",
                f"整理了近期关于 {keyword} 的高频踩坑点、工具对比与性价比方案，附完整参数清单与实测结论。",
                ["实测", "攻略", keyword],
                "normal",
                340,
                210,
                48,
                32,
            ),
            (
                f"2026 {keyword} 深度横评：新手怎么选不花冤枉钱",
                f"对比了市面上5款主流 {keyword} 方案，从上手门槛、稳定性、长期维护成本三个维度做打分。",
                ["测评", "干货", keyword],
                "normal",
                520,
                390,
                74,
                55,
            ),
            (
                f"一条视频看懂 {keyword} 核心工作流",
                f"用3分钟演示 {keyword} 从零搭建到自动化输出全流程，适合想要提升效率的同学参考。",
                ["效率工具", "教程", keyword],
                "video",
                260,
                185,
                31,
                42,
            ),
            (
                f"{keyword} 圈内最新趋势观察与案例拆解",
                f"近期围绕 {keyword} 出现了不少新玩法，重点拆解了头部账号的选题逻辑与转化路径。",
                ["趋势", "案例", keyword],
                "normal",
                195,
                120,
                26,
                19,
            ),
        ]

        results: list[NormalizedNote] = []
        count = min(max(limit, 1), len(templates))
        for idx in range(count):
            title, content, tags, note_type, likes, collects, comments, shares = templates[idx]
            note_hash = hashlib.md5(f"{keyword}:{idx}".encode()).hexdigest()[:16]
            note_id = f"66{note_hash[:22]}"
            # Deterministic incremental growth per invocation to test snapshot delta & trend lines
            growth_step = self._call_counter - 1
            inc_likes = likes + (base_seed % 50) + growth_step * (12 + idx * 5)
            inc_collects = collects + (base_seed % 30) + growth_step * (8 + idx * 3)
            inc_comments = comments + (base_seed % 10) + growth_step * (2 + idx)
            inc_shares = shares + (base_seed % 8) + growth_step * (1 + idx)

            results.append(
                NormalizedNote(
                    platform=self.platform_name,
                    platform_note_id=note_id,
                    title=title,
                    content=content,
                    note_type=note_type,  # type: ignore[arg-type]
                    author_id=f"mock_author_{idx + 1}",
                    author_name=f"效率研究员_{idx + 1}",
                    note_url=f"https://www.xiaohongshu.com/explore/{note_id}",
                    xsec_token=f"mock_xsec_{note_hash}",
                    cover_url=None,
                    tags=tags,
                    published_at=now - timedelta(hours=6 + idx * 8),
                    likes=inc_likes,
                    collects=inc_collects,
                    comments=inc_comments,
                    shares=inc_shares,
                    matched_keyword=keyword,
                    raw_payload={"source": "mock_xhs", "invocation": self._call_counter, "sort": sort},
                )
            )
        if sort == "time_descending":
            results.sort(key=lambda n: n.published_at or now, reverse=True)
        elif sort == "popularity_descending":
            results.sort(key=lambda n: n.likes, reverse=True)
        return results

    async def fetch_note_detail(
        self,
        note_id: str,
        credential: CredentialContext,
        xsec_token: str | None = None,
    ) -> NormalizedNote | None:
        now = datetime.now(UTC)
        return NormalizedNote(
            platform=self.platform_name,
            platform_note_id=note_id,
            title=f"Mock Note {note_id}",
            content="Fixture detailed note content for offline verification.",
            note_type="normal",
            author_id="mock_author_detail",
            author_name="效率研究员",
            note_url=f"https://www.xiaohongshu.com/explore/{note_id}",
            xsec_token=xsec_token,
            tags=["fixture"],
            published_at=now - timedelta(hours=4),
            likes=180,
            collects=95,
            comments=20,
            shares=12,
            matched_keyword="",
            raw_payload={"source": "mock_xhs_detail"},
        )
