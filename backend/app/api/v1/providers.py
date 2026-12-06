"""LLM Provider CRUD, activation, and live health-check endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.llm.registry import llm_registry
from app.models.entities import LLMProvider
from app.models.schemas import (
    DeleteResponse,
    LLMProviderCreate,
    LLMProviderOut,
    LLMProviderTestResponse,
    LLMProviderUpdate,
    mask_secret,
)
from app.services.trends import ensure_utc

router = APIRouter(prefix="/providers", tags=["providers"])


def _provider_to_out(provider: LLMProvider) -> LLMProviderOut:
    return LLMProviderOut(
        id=provider.id,
        name=provider.name,
        provider_type=provider.provider_type,
        base_url=provider.base_url,
        api_key_masked=mask_secret(provider.api_key),
        model=provider.model,
        temperature=provider.temperature,
        max_tokens=provider.max_tokens,
        timeout_seconds=provider.timeout_seconds,
        is_active=provider.is_active,
        last_tested_at=ensure_utc(provider.last_tested_at),
        last_test_status=provider.last_test_status,
        created_at=ensure_utc(provider.created_at) or datetime.now(UTC),
        updated_at=ensure_utc(provider.updated_at) or datetime.now(UTC),
    )


@router.get("", response_model=list[LLMProviderOut])
async def list_providers(
    session: AsyncSession = Depends(get_db),
) -> list[LLMProviderOut]:
    rows = list(
        (await session.execute(select(LLMProvider).order_by(LLMProvider.id.desc())))
        .scalars()
        .all()
    )
    return [_provider_to_out(p) for p in rows]


@router.post("", response_model=LLMProviderOut, status_code=status.HTTP_201_CREATED)
async def create_provider(
    payload: LLMProviderCreate,
    session: AsyncSession = Depends(get_db),
) -> LLMProviderOut:
    existing = (
        await session.execute(select(LLMProvider).where(LLMProvider.name == payload.name.strip()))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"LLM provider '{payload.name}' already exists",
        )

    if payload.is_active:
        await session.execute(update(LLMProvider).values(is_active=False))

    now = datetime.now(UTC)
    provider = LLMProvider(
        name=payload.name.strip(),
        provider_type=payload.provider_type,
        base_url=payload.base_url.strip(),
        api_key=payload.api_key.strip(),
        model=payload.model.strip(),
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        timeout_seconds=payload.timeout_seconds,
        is_active=payload.is_active,
        created_at=now,
        updated_at=now,
    )
    session.add(provider)
    await session.commit()
    await session.refresh(provider)
    return _provider_to_out(provider)


@router.patch("/{provider_id}", response_model=LLMProviderOut)
async def update_provider(
    provider_id: int,
    payload: LLMProviderUpdate,
    session: AsyncSession = Depends(get_db),
) -> LLMProviderOut:
    provider = await session.get(LLMProvider, provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"LLM provider {provider_id} not found")

    if payload.name is not None and payload.name.strip() != provider.name:
        dup = (
            await session.execute(
                select(LLMProvider).where(LLMProvider.name == payload.name.strip())
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise HTTPException(status_code=409, detail=f"LLM provider '{payload.name}' already exists")
        provider.name = payload.name.strip()

    if payload.provider_type is not None:
        provider.provider_type = payload.provider_type
    if payload.base_url is not None:
        provider.base_url = payload.base_url.strip()
    if payload.api_key is not None:
        provider.api_key = payload.api_key.strip()
    if payload.model is not None:
        provider.model = payload.model.strip()
    if payload.temperature is not None:
        provider.temperature = payload.temperature
    if payload.max_tokens is not None:
        provider.max_tokens = payload.max_tokens
    if payload.timeout_seconds is not None:
        provider.timeout_seconds = payload.timeout_seconds
    if payload.is_active is True:
        await session.execute(
            update(LLMProvider).where(LLMProvider.id != provider.id).values(is_active=False)
        )
        provider.is_active = True
    elif payload.is_active is False:
        provider.is_active = False

    provider.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(provider)
    return _provider_to_out(provider)


@router.post("/{provider_id}/activate", response_model=LLMProviderOut)
async def activate_provider(
    provider_id: int,
    session: AsyncSession = Depends(get_db),
) -> LLMProviderOut:
    provider = await session.get(LLMProvider, provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"LLM provider {provider_id} not found")

    await session.execute(update(LLMProvider).values(is_active=False))
    provider.is_active = True
    provider.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(provider)
    return _provider_to_out(provider)


@router.post("/{provider_id}/test", response_model=LLMProviderTestResponse)
async def test_provider(
    provider_id: int,
    session: AsyncSession = Depends(get_db),
) -> LLMProviderTestResponse:
    provider = await session.get(LLMProvider, provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"LLM provider {provider_id} not found")

    adapter = llm_registry.create(
        provider.provider_type,
        base_url=provider.base_url,
        api_key=provider.api_key,
        model=provider.model,
        temperature=provider.temperature,
        max_tokens=min(provider.max_tokens, 64),
        timeout=provider.timeout_seconds,
    )
    res = await adapter.health_check()
    if hasattr(adapter, "aclose"):
        await adapter.aclose()  # type: ignore[attr-defined]

    now = datetime.now(UTC)
    provider.last_tested_at = now
    provider.last_test_status = "ok" if res.get("ok") else "error"
    provider.updated_at = now
    await session.commit()

    return LLMProviderTestResponse(**res)


@router.delete("/{provider_id}", response_model=DeleteResponse)
async def delete_provider(
    provider_id: int,
    session: AsyncSession = Depends(get_db),
) -> DeleteResponse:
    provider = await session.get(LLMProvider, provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"LLM provider {provider_id} not found")
    await session.delete(provider)
    await session.commit()
    return DeleteResponse(deleted=True, id=provider_id)
