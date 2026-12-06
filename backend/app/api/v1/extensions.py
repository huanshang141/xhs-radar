"""Connectors, Assistant Skills, and Hy-Memory extension endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import BeforeValidator
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import default_connector_registry
from app.db import get_db
from app.extensions.hy_memory_adapter import HyMemorySdkAdapter
from app.extensions.memory_base import MEMORY_MODES, MEMORY_SCENES, MemoryScene
from app.extensions.orchestrator import AssistantOrchestrator, build_default_skill_registry
from app.llm.registry import llm_registry
from app.models.schemas import (
    AssistantQueryRequest,
    AssistantQueryResponse,
    ExtensionStatusResponse,
    MemoryCreateRequest,
    MemoryItemOut,
    MemoryListResponse,
)
from app.notifications.registry import notification_registry

router = APIRouter(prefix="/extensions", tags=["extensions"])


@router.get("/status", response_model=ExtensionStatusResponse)
async def get_extension_status() -> ExtensionStatusResponse:
    memory = HyMemorySdkAdapter()
    skills = build_default_skill_registry().list_skills()
    return ExtensionStatusResponse(
        connectors=default_connector_registry.list_connectors(),
        llm_adapters=llm_registry.list_adapters(),
        notification_channels=notification_registry.list_channels(),
        memory_backend=memory.backend_name,
        memory_modes=MEMORY_MODES,
        scenes=MEMORY_SCENES,
        skills=skills,
    )


@router.get("/memories", response_model=MemoryListResponse)
async def list_memories(
    user_id: str = Query(default="default_user"),
    scene: Annotated[
        MemoryScene | None,
        BeforeValidator(lambda v: None if isinstance(v, str) and not v.strip() else v),
        Query(),
    ] = None,
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db),
) -> MemoryListResponse:
    store = HyMemorySdkAdapter(session=session)
    records = await store.list_memories(user_id=user_id, scene=scene, limit=limit)
    items = [MemoryItemOut(**r.model_dump()) for r in records]
    return MemoryListResponse(items=items)


@router.post("/memories", response_model=MemoryItemOut, status_code=status.HTTP_201_CREATED)
async def create_memory(
    payload: MemoryCreateRequest,
    session: AsyncSession = Depends(get_db),
) -> MemoryItemOut:
    store = HyMemorySdkAdapter(session=session)
    record = await store.remember(
        user_id=payload.user_id,
        content=payload.content,
        scene=payload.scene,
        layer=payload.layer,
        mode=payload.mode,
        metadata=payload.metadata,
        expires_at=payload.expires_at,
    )
    await session.commit()
    return MemoryItemOut(**record.model_dump())


@router.post("/assistant/query", response_model=AssistantQueryResponse)
async def assistant_query(
    payload: AssistantQueryRequest,
    session: AsyncSession = Depends(get_db),
) -> AssistantQueryResponse:
    orchestrator = AssistantOrchestrator(memory_store=HyMemorySdkAdapter(session=session))
    res = await orchestrator.handle_query(
        query=payload.query,
        session=session,
        user_id=payload.user_id,
        scene=payload.scene,
    )
    await session.commit()
    return AssistantQueryResponse(**res)
