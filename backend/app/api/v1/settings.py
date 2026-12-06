"""Application settings (locale) and customizable LLM report prompt endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.llm.summarizer import TopicSummarizer
from app.models.entities import Note, Topic
from app.models.schemas import (
    AppSettingsOut,
    AppSettingsUpdate,
    DeleteResponse,
    PromptPreviewRequest,
    PromptPreviewResponse,
    PromptSettingsOut,
    PromptSettingsUpdate,
    PromptVersionOut,
)
from app.services.prompts import (
    SUPPORTED_LOCALES,
    activate_prompt_version,
    delete_prompt_version,
    get_app_locale,
    get_prompt_settings,
    list_prompt_versions,
    reset_prompt_settings,
    save_prompt_settings,
    set_app_locale,
)
from app.services.reporting import select_report_candidates

router = APIRouter(prefix="/settings", tags=["settings"])


def _sample_notes_for_preview() -> list[Note]:
    now = datetime.now(UTC)
    return [
        Note(
            id=1,
            platform="xiaohongshu",
            platform_note_id="sample_demo_001",
            matched_keywords_json=["手冲咖啡", "磨豆机"],
            title="手冲咖啡新手避坑：3款热门手摇磨豆机实测对比",
            content="对比了三款常见手摇磨豆机在浅烘豆下的出粉均匀度与细粉率，附研磨刻度建议。",
            note_type="normal",
            author_name="咖啡实验室",
            note_url="https://www.xiaohongshu.com/explore/sample_demo_001",
            tags_json=["手冲咖啡", "咖啡器具", "测评"],
            latest_likes=680,
            latest_collects=412,
            latest_comments=58,
            latest_shares=39,
            latest_heat_score=1641.5,
            heat_delta=128.0,
            first_seen_at=now,
            last_seen_at=now,
        ),
        Note(
            id=2,
            platform="xiaohongshu",
            platform_note_id="sample_demo_002",
            matched_keywords_json=["手冲咖啡"],
            title="居家角咖啡吧台极简搭建：千元内高性价比方案",
            content="分享租房也能用的咖啡角动线设计、滤杯选择与日常清洁小技巧。",
            note_type="normal",
            author_name="居家生活家",
            note_url="https://www.xiaohongshu.com/explore/sample_demo_002",
            tags_json=["咖啡角", "居家好物"],
            latest_likes=340,
            latest_collects=265,
            latest_comments=27,
            latest_shares=18,
            latest_heat_score=958.0,
            heat_delta=42.5,
            first_seen_at=now,
            last_seen_at=now,
        ),
    ]


@router.get("/app", response_model=AppSettingsOut)
async def read_app_settings(session: AsyncSession = Depends(get_db)) -> AppSettingsOut:
    locale = await get_app_locale(session)
    return AppSettingsOut(locale=locale, supported_locales=list(SUPPORTED_LOCALES))  # type: ignore[arg-type]


@router.patch("/app", response_model=AppSettingsOut)
async def update_app_settings(
    payload: AppSettingsUpdate,
    session: AsyncSession = Depends(get_db),
) -> AppSettingsOut:
    locale = await set_app_locale(session, payload.locale)
    return AppSettingsOut(locale=locale, supported_locales=list(SUPPORTED_LOCALES))  # type: ignore[arg-type]


@router.get("/prompts", response_model=PromptSettingsOut)
async def read_prompt_settings(
    session: AsyncSession = Depends(get_db),
) -> PromptSettingsOut:
    data = await get_prompt_settings(session)
    return PromptSettingsOut(**data)


@router.put("/prompts", response_model=PromptSettingsOut)
async def update_prompt_settings(
    payload: PromptSettingsUpdate,
    session: AsyncSession = Depends(get_db),
) -> PromptSettingsOut:
    try:
        data = await save_prompt_settings(
            session,
            system_prompt=payload.system_prompt,
            user_prompt_template=payload.user_prompt_template,
            name=payload.name,
            change_note=payload.change_note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return PromptSettingsOut(**data)


@router.get("/prompts/versions", response_model=list[PromptVersionOut])
async def get_prompt_versions(
    session: AsyncSession = Depends(get_db),
) -> list[PromptVersionOut]:
    rows = await list_prompt_versions(session, scope="global")
    return [PromptVersionOut(**r) for r in rows]


@router.post("/prompts/versions/{version_id}/activate", response_model=PromptSettingsOut)
async def activate_prompt(
    version_id: int,
    session: AsyncSession = Depends(get_db),
) -> PromptSettingsOut:
    try:
        data = await activate_prompt_version(session, version_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return PromptSettingsOut(**data)


@router.delete("/prompts/versions/{version_id}", response_model=DeleteResponse)
async def remove_prompt_version(
    version_id: int,
    session: AsyncSession = Depends(get_db),
) -> DeleteResponse:
    try:
        await delete_prompt_version(session, version_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return DeleteResponse(deleted=True, id=version_id)


@router.post("/prompts/reset", response_model=PromptSettingsOut)
async def reset_prompts(session: AsyncSession = Depends(get_db)) -> PromptSettingsOut:
    data = await reset_prompt_settings(session)
    return PromptSettingsOut(**data)


@router.post("/prompts/preview", response_model=PromptPreviewResponse)
async def preview_prompts(
    payload: PromptPreviewRequest,
    session: AsyncSession = Depends(get_db),
) -> PromptPreviewResponse:
    saved = await get_prompt_settings(session)
    sys_prompt = (payload.system_prompt or "").strip() or saved["system_prompt"]
    user_tpl = (payload.user_prompt_template or "").strip() or saved["user_prompt_template"]

    topic_name = "手冲咖啡与器具趋势（示例）"
    keywords: list[str] = ["手冲咖啡", "磨豆机"]
    topic_custom = payload.topic_custom_prompt
    notes: list[Note] = []
    used_real_notes = False

    if payload.topic_id is not None:
        topic = await session.get(Topic, payload.topic_id)
        if topic is None:
            raise HTTPException(status_code=404, detail=f"Topic {payload.topic_id} not found")
        topic_name = topic.name
        keywords = list(topic.keywords_json or [])
        if topic_custom is None:
            topic_custom = topic.custom_prompt
        notes = await select_report_candidates(
            session,
            topic_id=topic.id,
            days=payload.days,
            include_already_reported=True,
        )
        if notes:
            used_real_notes = True

    if not notes:
        notes = _sample_notes_for_preview()

    summarizer = TopicSummarizer()
    messages = summarizer.build_messages(
        topic_name,
        notes,
        system_prompt=sys_prompt,
        user_prompt_template=user_tpl,
        topic_custom_prompt=topic_custom,
        custom_prompt_override=payload.custom_prompt_override,
        keywords=keywords,
        period_days=payload.days,
    )
    return PromptPreviewResponse(
        system_prompt=messages[0]["content"],
        user_prompt=messages[1]["content"],
        sample_note_count=len(notes),
        used_real_notes=used_real_notes,
    )
