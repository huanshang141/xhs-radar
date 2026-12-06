"""Abstract MemoryStore contracts modeled after Tencent-Hunyuan/Hy-Memory."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

MemoryScene = Literal["chat", "working", "coding"]
MemoryMode = Literal["lite", "pro", "ultra"]
ChatLayer = Literal[
    "L0_BASIC_INFO",
    "L1_RAW",
    "L2_FACT",
    "L3_SUMMARY",
    "L4_IDENTITY",
    "L5_KNOWLEDGE",
    "L6_SCHEMA",
    "L7_INTENTION",
]

MEMORY_SCENES: list[str] = ["chat", "working", "coding"]
MEMORY_MODES: list[str] = ["lite", "pro", "ultra"]
CHAT_LAYERS: list[str] = [
    "L0_BASIC_INFO",
    "L1_RAW",
    "L2_FACT",
    "L3_SUMMARY",
    "L4_IDENTITY",
    "L5_KNOWLEDGE",
    "L6_SCHEMA",
    "L7_INTENTION",
]


class MemoryRecordDTO(BaseModel):
    id: int
    user_id: str
    scene: str
    layer: str
    mode: str
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    expires_at: datetime | None = None
    created_at: datetime


class MemoryStore(ABC):
    """Abstract memory store aligned with Hy-Memory's 3 scenes, 3 modes, and L0-L7 layers."""

    backend_name: Literal["hy_memory_sdk", "local_sqlite"]

    @abstractmethod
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
        """Persist a memory record."""

    @abstractmethod
    async def recall(
        self,
        *,
        user_id: str,
        query: str,
        scene: MemoryScene | None = None,
        limit: int = 10,
    ) -> list[MemoryRecordDTO]:
        """Recall relevant non-expired memory records for the user."""

    @abstractmethod
    async def evolve(self, *, user_id: str) -> dict[str, Any]:
        """System 2 consolidation hook: expire stale L7 intentions and synthesize L6 schema."""

    @abstractmethod
    async def list_memories(
        self,
        *,
        user_id: str = "default_user",
        scene: MemoryScene | None = None,
        limit: int = 50,
    ) -> list[MemoryRecordDTO]:
        """List stored memory records for inspection."""
