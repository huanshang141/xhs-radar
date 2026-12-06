"""Platform credentials CRUD and live verification endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import default_connector_registry
from app.connectors.base import CredentialContext
from app.db import get_db
from app.models.entities import PlatformCredential
from app.models.schemas import (
    CredentialCreate,
    CredentialUpdate,
    CredentialVerifyResponse,
    DeleteResponse,
    PlatformCredentialOut,
    XhsQrSessionOut,
    XhsQrStartRequest,
    mask_cookie_preview,
)
from app.services.curl_parser import parse_curl_or_cookie
from app.services.trends import ensure_utc
from app.services.xhs_qr_auth import XhsQrSession, xhs_qr_auth_service

router = APIRouter(prefix="/credentials", tags=["credentials"])


def _cred_to_out(cred: PlatformCredential) -> PlatformCredentialOut:
    return PlatformCredentialOut(
        id=cred.id,
        name=cred.name,
        platform=cred.platform,
        auth_type=cred.auth_type,
        cookie_preview=mask_cookie_preview(cred.cookie_str),
        header_keys=sorted((cred.headers_json or {}).keys()),
        is_active=cred.is_active,
        status=cred.status,
        last_verified_at=ensure_utc(cred.last_verified_at),
        last_error=cred.last_error,
        created_at=ensure_utc(cred.created_at) or datetime.now(UTC),
        updated_at=ensure_utc(cred.updated_at) or datetime.now(UTC),
    )


@router.get("", response_model=list[PlatformCredentialOut])
async def list_credentials(
    session: AsyncSession = Depends(get_db),
) -> list[PlatformCredentialOut]:
    creds = list(
        (
            await session.execute(
                select(PlatformCredential).order_by(PlatformCredential.id.desc())
            )
        )
        .scalars()
        .all()
    )
    return [_cred_to_out(c) for c in creds]


@router.post("", response_model=PlatformCredentialOut, status_code=status.HTTP_201_CREATED)
async def create_credential(
    payload: CredentialCreate,
    session: AsyncSession = Depends(get_db),
) -> PlatformCredentialOut:
    parsed = parse_curl_or_cookie(
        raw_input=payload.raw_input,
        cookie_str=payload.cookie_str,
        headers_json=payload.headers_json,
    )
    platform = payload.platform.strip().lower()
    if payload.is_active:
        await session.execute(
            update(PlatformCredential)
            .where(PlatformCredential.platform == platform)
            .values(is_active=False)
        )

    now = datetime.now(UTC)
    cred = PlatformCredential(
        name=payload.name.strip(),
        platform=platform,
        auth_type=payload.auth_type or parsed.detected_auth_type,
        cookie_str=parsed.cookie_str,
        headers_json=parsed.headers,
        is_active=payload.is_active,
        status="unverified",
        created_at=now,
        updated_at=now,
    )
    session.add(cred)
    await session.commit()
    await session.refresh(cred)
    return _cred_to_out(cred)


@router.patch("/{cred_id}", response_model=PlatformCredentialOut)
async def update_credential(
    cred_id: int,
    payload: CredentialUpdate,
    session: AsyncSession = Depends(get_db),
) -> PlatformCredentialOut:
    cred = await session.get(PlatformCredential, cred_id)
    if cred is None:
        raise HTTPException(status_code=404, detail=f"Credential {cred_id} not found")

    if payload.name is not None:
        cred.name = payload.name.strip()
    if payload.platform is not None:
        cred.platform = payload.platform.strip().lower()
    if payload.auth_type is not None:
        cred.auth_type = payload.auth_type

    if payload.raw_input is not None or payload.cookie_str is not None or payload.headers_json is not None:
        parsed = parse_curl_or_cookie(
            raw_input=payload.raw_input,
            cookie_str=payload.cookie_str if payload.cookie_str is not None else cred.cookie_str,
            headers_json=payload.headers_json if payload.headers_json is not None else cred.headers_json,
        )
        cred.cookie_str = parsed.cookie_str
        cred.headers_json = parsed.headers
        cred.status = "unverified"

    if payload.is_active is True:
        await session.execute(
            update(PlatformCredential)
            .where(
                PlatformCredential.platform == cred.platform,
                PlatformCredential.id != cred.id,
            )
            .values(is_active=False)
        )
        cred.is_active = True
    elif payload.is_active is False:
        cred.is_active = False

    cred.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(cred)
    return _cred_to_out(cred)


@router.delete("/{cred_id}", response_model=DeleteResponse)
async def delete_credential(
    cred_id: int,
    session: AsyncSession = Depends(get_db),
) -> DeleteResponse:
    cred = await session.get(PlatformCredential, cred_id)
    if cred is None:
        raise HTTPException(status_code=404, detail=f"Credential {cred_id} not found")
    await session.delete(cred)
    await session.commit()
    return DeleteResponse(deleted=True, id=cred_id)


@router.post("/{cred_id}/verify", response_model=CredentialVerifyResponse)
async def verify_credential(
    cred_id: int,
    session: AsyncSession = Depends(get_db),
) -> CredentialVerifyResponse:
    cred = await session.get(PlatformCredential, cred_id)
    if cred is None:
        raise HTTPException(status_code=404, detail=f"Credential {cred_id} not found")

    try:
        connector = default_connector_registry.get(cred.platform, "live_api")
    except KeyError:
        connector = default_connector_registry.get(cred.platform, "rss_stub")

    ctx = CredentialContext(
        cookie_str=cred.cookie_str or "",
        headers=dict(cred.headers_json or {}),
        auth_type=cred.auth_type,
    )
    result = await connector.verify_auth(ctx)

    now = datetime.now(UTC)
    cred.status = result.status
    cred.last_verified_at = now
    cred.last_error = None if result.valid else result.message
    cred.updated_at = now

    await session.commit()
    await session.refresh(cred)
    return CredentialVerifyResponse(
        credential=_cred_to_out(cred),
        valid=result.valid,
        status=result.status,
        message=result.message,
        details=result.details,
    )


def _qr_session_to_out(
    sess: XhsQrSession,
    cred: PlatformCredential | None = None,
) -> XhsQrSessionOut:
    return XhsQrSessionOut(
        session_id=sess.session_id,
        status=sess.status,
        qr_image_data_url=sess.qr_image_data_url,
        expires_in_seconds=sess.expires_in_seconds,
        expires_at=sess.expires_at,
        message=sess.message,
        nickname=sess.nickname,
        credential_id=sess.credential_id,
        credential=_cred_to_out(cred) if cred is not None else None,
    )


@router.post("/xhs/qr/start", response_model=XhsQrSessionOut, status_code=status.HTTP_201_CREATED)
async def start_xhs_qr_login(
    payload: XhsQrStartRequest | None = None,
) -> XhsQrSessionOut:
    try:
        sess = await xhs_qr_auth_service.start_session(
            name=payload.name if payload else None,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"启动小红书扫码登录失败：{exc}",
        ) from exc
    return _qr_session_to_out(sess)


@router.get("/xhs/qr/{session_id}/status", response_model=XhsQrSessionOut)
async def poll_xhs_qr_login(
    session_id: str,
    session: AsyncSession = Depends(get_db),
) -> XhsQrSessionOut:
    try:
        sess, cred = await xhs_qr_auth_service.poll_session(session_id, session)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"查询小红书扫码状态失败：{exc}",
        ) from exc
    return _qr_session_to_out(sess, cred)


@router.delete("/xhs/qr/{session_id}", response_model=DeleteResponse)
async def cancel_xhs_qr_login(session_id: str) -> DeleteResponse:
    xhs_qr_auth_service.cancel_session(session_id)
    return DeleteResponse(deleted=True, id=0)
