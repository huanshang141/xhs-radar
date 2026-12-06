"""Local SQLite MemoryStore and optional Tencent-Hunyuan/Hy-Memory SDK adapter."""

from __future__ import annotations

import contextlib
import re
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db_module
from app.config import get_settings
from app.extensions.memory_base import (
    MemoryMode,
    MemoryRecordDTO,
    MemoryScene,
    MemoryStore,
)
from app.models.entities import AssistantMemoryRecord
from app.services.trends import ensure_utc


def _to_dto(row: AssistantMemoryRecord) -> MemoryRecordDTO:
    return MemoryRecordDTO(
        id=row.id,
        user_id=row.user_id,
        scene=row.scene,
        layer=row.layer,
        mode=row.mode,
        content=row.content,
        metadata=dict(row.metadata_json or {}),
        expires_at=ensure_utc(row.expires_at),
        created_at=ensure_utc(row.created_at) or datetime.now(UTC),
    )


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[\w\u4e00-\u9fff]+", text.lower())
    # Include character bigrams for CJK queries without whitespace
    bigrams: set[str] = set()
    for tok in tokens:
        if any("\u4e00" <= ch <= "\u9fff" for ch in tok) and len(tok) >= 2:
            for i in range(len(tok) - 1):
                bigrams.add(tok[i : i + 2])
    return set(tokens) | bigrams


class LocalSqliteMemoryStore(MemoryStore):
    """Zero-external-dependency SQLite memory store implementing L0-L7 layers and expiry."""

    backend_name: Literal["hy_memory_sdk", "local_sqlite"] = "local_sqlite"

    def __init__(self, session: AsyncSession | None = None) -> None:
        self._session = session

    async def _run_in_session(self, fn: Any) -> Any:
        if self._session is not None:
            return await fn(self._session)
        async with db_module.AsyncSessionLocal() as session:
            result = await fn(session)
            await session.commit()
            return result

    async def remember(
        self,
        *,
        user_id: str,
        content: str,
        scene: MemoryScene = "chat",
        layer: str = "L2_FACT",
        mode: MemoryMode = "pro",
        metadata: dict[str, Any] | None = None,
        expires_at: datetime | None = None,
    ) -> MemoryRecordDTO:
        async def _op(session: AsyncSession) -> MemoryRecordDTO:
            row = AssistantMemoryRecord(
                user_id=user_id,
                scene=scene,
                layer=layer,
                mode=mode,
                content=content.strip(),
                metadata_json=dict(metadata or {}),
                expires_at=ensure_utc(expires_at),
                created_at=datetime.now(UTC),
            )
            session.add(row)
            await session.flush()
            await session.refresh(row)
            return _to_dto(row)

        return await self._run_in_session(_op)

    async def recall(
        self,
        *,
        user_id: str,
        query: str,
        scene: MemoryScene | None = None,
        limit: int = 10,
    ) -> list[MemoryRecordDTO]:
        now = datetime.now(UTC)
        q_lower = query.strip().lower()
        q_tokens = _tokenize(query)

        async def _op(session: AsyncSession) -> list[MemoryRecordDTO]:
            stmt = select(AssistantMemoryRecord).where(
                AssistantMemoryRecord.user_id == user_id
            )
            if scene is not None:
                stmt = stmt.where(AssistantMemoryRecord.scene == scene)
            stmt = stmt.order_by(AssistantMemoryRecord.created_at.desc()).limit(200)
            rows = list((await session.execute(stmt)).scalars().all())

            scored: list[tuple[float, AssistantMemoryRecord]] = []
            for row in rows:
                exp = ensure_utc(row.expires_at)
                if exp is not None and exp <= now:
                    # L7_INTENTION expiry demotion: expired intentions are not actively recalled
                    continue
                text_lower = row.content.lower()
                c_tokens = _tokenize(row.content)
                overlap = len(q_tokens & c_tokens)
                score = float(overlap)
                if q_lower and q_lower in text_lower:
                    score += 5.0
                if row.layer in ("L4_IDENTITY", "L6_SCHEMA", "L7_INTENTION"):
                    score += 0.25
                if score > 0 or not q_tokens:
                    scored.append((score, row))

            scored.sort(
                key=lambda item: (
                    item[0],
                    ensure_utc(item[1].created_at) or datetime.min.replace(tzinfo=UTC),
                ),
                reverse=True,
            )
            return [_to_dto(r) for _, r in scored[:limit]]

        return await self._run_in_session(_op)

    async def evolve(self, *, user_id: str) -> dict[str, Any]:
        now = datetime.now(UTC)

        async def _op(session: AsyncSession) -> dict[str, Any]:
            stmt = (
                select(AssistantMemoryRecord)
                .where(AssistantMemoryRecord.user_id == user_id)
                .order_by(AssistantMemoryRecord.created_at.desc())
            )
            rows = list((await session.execute(stmt)).scalars().all())

            expired_demoted = 0
            recent_facts: list[AssistantMemoryRecord] = []
            for row in rows:
                exp = ensure_utc(row.expires_at)
                if exp is not None and exp <= now and not (row.metadata_json or {}).get("expired"):
                    meta = dict(row.metadata_json or {})
                    meta["expired"] = True
                    meta["demoted_at"] = now.isoformat()
                    row.metadata_json = meta
                    expired_demoted += 1
                elif row.layer in ("L1_RAW", "L2_FACT"):
                    recent_facts.append(row)

            schema_created = False
            if len(recent_facts) >= 3:
                bullets = "; ".join(f.content[:80] for f in recent_facts[:5])
                schema_row = AssistantMemoryRecord(
                    user_id=user_id,
                    scene="chat",
                    layer="L6_SCHEMA",
                    mode="pro",
                    content=f"Consolidated user pattern schema from {len(recent_facts)} facts: {bullets}",
                    metadata_json={"source_count": len(recent_facts), "consolidated_at": now.isoformat()},
                    created_at=now,
                )
                session.add(schema_row)
                schema_created = True

            await session.flush()
            return {
                "backend": self.backend_name,
                "expired_demoted": expired_demoted,
                "schema_created": schema_created,
            }

        return await self._run_in_session(_op)

    async def list_memories(
        self,
        *,
        user_id: str = "default_user",
        scene: MemoryScene | None = None,
        limit: int = 50,
    ) -> list[MemoryRecordDTO]:
        async def _op(session: AsyncSession) -> list[MemoryRecordDTO]:
            stmt = select(AssistantMemoryRecord).where(
                AssistantMemoryRecord.user_id == user_id
            )
            if scene is not None:
                stmt = stmt.where(AssistantMemoryRecord.scene == scene)
            stmt = stmt.order_by(AssistantMemoryRecord.created_at.desc()).limit(limit)
            rows = list((await session.execute(stmt)).scalars().all())
            return [_to_dto(r) for r in rows]

        return await self._run_in_session(_op)


class HyMemorySdkAdapter(MemoryStore):
    """Adapter wrapping `hy_memory.HyMemoryClient` when installed, with LocalSqlite fallback."""

    def __init__(self, session: AsyncSession | None = None) -> None:
        self._fallback = LocalSqliteMemoryStore(session=session)
        self._sdk_client: Any = self._try_init_sdk()
        self.backend_name: Literal["hy_memory_sdk", "local_sqlite"] = (
            "hy_memory_sdk" if self._sdk_client is not None else "local_sqlite"
        )

    def _try_init_sdk(self) -> Any:
        settings = get_settings()
        if not (settings.MEMORY_LLM_BASE_URL and settings.MEMORY_LLM_API_KEY):
            return None
        try:
            from hy_memory import HyMemoryClient  # type: ignore[import-not-found]

            return HyMemoryClient(
                llm_base_url=settings.MEMORY_LLM_BASE_URL,
                llm_api_key=settings.MEMORY_LLM_API_KEY,
                llm_model=settings.MEMORY_LLM_MODEL or "gpt-4o-mini",
            )
        except Exception:
            return None

    async def remember(
        self,
        *,
        user_id: str,
        content: str,
        scene: MemoryScene = "chat",
        layer: str = "L2_FACT",
        mode: MemoryMode = "pro",
        metadata: dict[str, Any] | None = None,
        expires_at: datetime | None = None,
    ) -> MemoryRecordDTO:
        record = await self._fallback.remember(
            user_id=user_id,
            content=content,
            scene=scene,
            layer=layer,
            mode=mode,
            metadata=metadata,
            expires_at=expires_at,
        )
        if self._sdk_client is not None:
            with contextlib.suppress(Exception):
                self._sdk_client.add(
                    user_id=user_id,
                    content=content,
                    scene=scene,
                    mode=mode,
                    metadata=metadata or {},
                )
        return record

    async def recall(
        self,
        *,
        user_id: str,
        query: str,
        scene: MemoryScene | None = None,
        limit: int = 10,
    ) -> list[MemoryRecordDTO]:
        local_hits = await self._fallback.recall(
            user_id=user_id,
            query=query,
            scene=scene,
            limit=limit,
        )
        if self._sdk_client is not None and hasattr(self._sdk_client, "search"):
            with contextlib.suppress(Exception):
                sdk_raw = self._sdk_client.search(
                    user_id=user_id,
                    query=query,
                    scene=scene or "chat",
                    limit=limit,
                )
                sdk_items = sdk_raw if isinstance(sdk_raw, list) else (sdk_raw or {}).get("items", [])
                if sdk_items and not local_hits:
                    now = datetime.now(UTC)
                    converted: list[MemoryRecordDTO] = []
                    for idx, item in enumerate(sdk_items[:limit], start=1):
                        if isinstance(item, dict):
                            converted.append(
                                MemoryRecordDTO(
                                    id=int(item.get("id") or idx),
                                    user_id=str(item.get("user_id") or user_id),
                                    scene=str(item.get("scene") or scene or "chat"),
                                    layer=str(item.get("layer") or "L2_FACT"),
                                    mode=str(item.get("mode") or "pro"),
                                    content=str(item.get("content") or item.get("text") or ""),
                                    metadata=dict(item.get("metadata") or {}),
                                    expires_at=None,
                                    created_at=now,
                                )
                            )
                    if converted:
                        return converted
        return local_hits

    async def evolve(self, *, user_id: str) -> dict[str, Any]:
        if self._sdk_client is not None and hasattr(self._sdk_client, "evolve"):
            with contextlib.suppress(Exception):
                self._sdk_client.evolve(user_id=user_id)
        result = await self._fallback.evolve(user_id=user_id)
        result["backend"] = self.backend_name
        return result

    async def list_memories(
        self,
        *,
        user_id: str = "default_user",
        scene: MemoryScene | None = None,
        limit: int = 50,
    ) -> list[MemoryRecordDTO]:
        return await self._fallback.list_memories(
            user_id=user_id,
            scene=scene,
            limit=limit,
        )
