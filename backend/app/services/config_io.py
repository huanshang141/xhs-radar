"""Versioned JSON configuration export, starter template, and dry-run-capable import."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import PromptVersion, ScheduleJob, Topic
from app.models.schemas import (
    ConfigBundle,
    ConfigImportSectionCounts,
    ConfigSectionName,
)
from app.services.blocklist import (
    get_blocklist_settings,
    normalize_blocklist,
    save_blocklist_settings,
)
from app.services.cron_utils import validate_cron_and_timezone
from app.services.prompts import (
    DEFAULT_SYSTEM_PROMPT_ZH,
    DEFAULT_USER_PROMPT_TEMPLATE_ZH,
    PROMPT_PRESETS,
    ensure_default_global_prompt_version,
    get_app_locale,
    set_app_locale,
)
from app.services.risk_control import (
    DEFAULT_RISK_CONTROL,
    get_risk_control_settings,
    normalize_risk_control,
    save_risk_control_settings,
)
from app.services.scheduler import compute_schedule_next_run, scheduler_service

ALL_CONFIG_SECTIONS: tuple[ConfigSectionName, ...] = (
    "topics",
    "schedules",
    "prompts",
    "risk_control",
    "blocklist",
    "app_settings",
)


def parse_sections_param(sections_raw: str | None) -> list[ConfigSectionName]:
    if not sections_raw or not sections_raw.strip():
        return list(ALL_CONFIG_SECTIONS)
    requested: list[ConfigSectionName] = []
    for part in sections_raw.split(","):
        cleaned = part.strip()
        if cleaned in ALL_CONFIG_SECTIONS and cleaned not in requested:
            requested.append(cleaned)  # type: ignore[arg-type]
    if not requested:
        raise ValueError("No valid config sections selected")
    return requested


async def export_config_bundle(
    session: AsyncSession,
    *,
    sections: list[ConfigSectionName] | None = None,
) -> dict[str, Any]:
    """Export non-secret workspace configuration as a portable v1 JSON bundle."""
    selected = list(sections) if sections else list(ALL_CONFIG_SECTIONS)
    now = datetime.now(UTC)

    topics_out: list[dict[str, Any]] = []
    topic_name_by_id: dict[int, str] = {}

    all_topics = list((await session.execute(select(Topic).order_by(Topic.id.asc()))).scalars().all())
    for t in all_topics:
        topic_name_by_id[t.id] = t.name
        if "topics" in selected:
            topics_out.append(
                {
                    "name": t.name,
                    "platform": t.platform,
                    "keywords": list(t.keywords_json or []),
                    "connector_mode": t.connector_mode,
                    "max_notes_per_run": t.max_notes_per_run,
                    "search_sort": t.search_sort or "general",
                    "max_note_age_days": t.max_note_age_days,
                    "report_sort_by": t.report_sort_by or "heat",
                    "custom_prompt": t.custom_prompt,
                    "enabled": bool(t.enabled),
                }
            )

    schedules_out: list[dict[str, Any]] = []
    if "schedules" in selected:
        all_jobs = list(
            (await session.execute(select(ScheduleJob).order_by(ScheduleJob.id.asc()))).scalars().all()
        )
        for job in all_jobs:
            tnames = [
                topic_name_by_id[tid]
                for tid in job.resolved_topic_ids()
                if tid in topic_name_by_id
            ]
            schedules_out.append(
                {
                    "name": job.name,
                    "job_type": job.job_type,
                    "topic_name": tnames[0] if len(tnames) == 1 else None,
                    "topic_names": tnames,
                    "trigger_type": job.trigger_type,
                    "interval_minutes": job.interval_minutes,
                    "cron_expr": job.cron_expr,
                    "timezone": job.timezone or "Asia/Shanghai",
                    "max_notes_per_run": job.max_notes_per_run,
                    "report_days": job.report_days,
                    "include_already_reported": bool(job.include_already_reported),
                    "enabled": bool(job.enabled),
                }
            )

    prompts_out: list[dict[str, Any]] = []
    if "prompts" in selected:
        await ensure_default_global_prompt_version(session)
        versions = list(
            (
                await session.execute(
                    select(PromptVersion)
                    .where(PromptVersion.scope == "global")
                    .order_by(PromptVersion.version.asc())
                )
            )
            .scalars()
            .all()
        )
        for v in versions:
            is_builtin_v1 = (
                v.version == 1
                and v.system_prompt == DEFAULT_SYSTEM_PROMPT_ZH
                and v.user_prompt_template == DEFAULT_USER_PROMPT_TEMPLATE_ZH
            )
            if is_builtin_v1 and not v.is_active:
                continue
            prompts_out.append(
                {
                    "name": v.name,
                    "change_note": v.change_note,
                    "system_prompt": v.system_prompt,
                    "user_prompt_template": v.user_prompt_template,
                    "is_active": bool(v.is_active),
                }
            )

    risk_out: dict[str, Any] | None = None
    if "risk_control" in selected:
        rc = await get_risk_control_settings(session)
        risk_out = normalize_risk_control(rc)

    blocklist_out: dict[str, Any] | None = None
    if "blocklist" in selected:
        bl = await get_blocklist_settings(session)
        blocklist_out = normalize_blocklist(bl)

    app_out: dict[str, Any] | None = None
    if "app_settings" in selected:
        locale = await get_app_locale(session)
        app_out = {"locale": locale}

    return {
        "schema_version": 1,
        "app": "xhs-radar",
        "exported_at": now,
        "includes_secrets": False,
        "sections": selected,
        "topics": topics_out,
        "schedules": schedules_out,
        "prompts": prompts_out,
        "risk_control": risk_out,
        "blocklist": blocklist_out,
        "app_settings": app_out,
    }


def build_starter_deal_hunter_bundle() -> dict[str, Any]:
    """Return a ready-to-import starter bundle tailored for timely HK card / deal / top-up monitoring."""
    deal_preset = next((p for p in PROMPT_PRESETS if p["id"] == "deal_hunter"), PROMPT_PRESETS[0])
    now = datetime.now(UTC)

    topics = [
        {
            "name": "港卡开户与返现羊毛",
            "platform": "xiaohongshu",
            "keywords": ["港卡 羊毛 最新", "香港银行卡 返现"],
            "connector_mode": "live_api",
            "max_notes_per_run": 20,
            "search_sort": "time_descending",
            "max_note_age_days": 3,
            "report_sort_by": "recent",
            "custom_prompt": (
                "重点筛选香港银行（汇丰、中银香港、渣打、ZA Bank 等）开户奖励、消费返现、汇率补贴或免手续费活动，"
                "过滤纯科普开户流程与历史旧帖。"
            ),
            "enabled": True,
        },
        {
            "name": "话费充值折扣羊毛",
            "platform": "xiaohongshu",
            "keywords": ["话费 立减 羊毛", "充值 话费 折扣"],
            "connector_mode": "live_api",
            "max_notes_per_run": 20,
            "search_sort": "time_descending",
            "max_note_age_days": 3,
            "report_sort_by": "recent",
            "custom_prompt": (
                "提取三大运营商、云闪付、支付宝、微信或银行 App 话费立减/慢充折扣活动，"
                "务必注明折扣幅度、名额限制与参与入口。"
            ),
            "enabled": True,
        },
        {
            "name": "银行卡与支付立减羊毛",
            "platform": "xiaohongshu",
            "keywords": ["信用卡 立减 羊毛", "云闪付 优惠 最新"],
            "connector_mode": "live_api",
            "max_notes_per_run": 20,
            "search_sort": "time_descending",
            "max_note_age_days": 3,
            "report_sort_by": "recent",
            "custom_prompt": (
                "聚焦近期可领的信用卡刷卡金、立减金、微信/支付宝支付券与商超满减，"
                "剔除需要高额资产达标或仅限特定城市的长期常规活动。"
            ),
            "enabled": True,
        },
    ]

    schedules = [
        {
            "name": "港卡羊毛 · 早晚定时采集",
            "job_type": "crawl",
            "topic_name": "港卡开户与返现羊毛",
            "trigger_type": "cron",
            "interval_minutes": None,
            "cron_expr": "30 9,21 * * *",
            "timezone": "Asia/Shanghai",
            "max_notes_per_run": 20,
            "report_days": 1,
            "include_already_reported": False,
            "enabled": True,
        },
        {
            "name": "话费折扣 · 早晚定时采集",
            "job_type": "crawl",
            "topic_name": "话费充值折扣羊毛",
            "trigger_type": "cron",
            "interval_minutes": None,
            "cron_expr": "40 9,21 * * *",
            "timezone": "Asia/Shanghai",
            "max_notes_per_run": 20,
            "report_days": 1,
            "include_already_reported": False,
            "enabled": True,
        },
        {
            "name": "银行卡立减 · 早晚定时采集",
            "job_type": "crawl",
            "topic_name": "银行卡与支付立减羊毛",
            "trigger_type": "cron",
            "interval_minutes": None,
            "cron_expr": "50 9,21 * * *",
            "timezone": "Asia/Shanghai",
            "max_notes_per_run": 20,
            "report_days": 1,
            "include_already_reported": False,
            "enabled": True,
        },
        {
            "name": "全主题羊毛 · 每日早晚速报",
            "job_type": "report",
            "topic_name": None,
            "trigger_type": "cron",
            "interval_minutes": None,
            "cron_expr": "10 10,22 * * *",
            "timezone": "Asia/Shanghai",
            "max_notes_per_run": None,
            "report_days": 1,
            "include_already_reported": False,
            "enabled": True,
        },
    ]

    return {
        "schema_version": 1,
        "app": "xhs-radar",
        "exported_at": now,
        "includes_secrets": False,
        "sections": ["topics", "schedules", "prompts", "risk_control", "app_settings"],
        "topics": topics,
        "schedules": schedules,
        "prompts": [
            {
                "name": deal_preset["name_zh"],
                "change_note": "时效羊毛监控推荐模板",
                "system_prompt": deal_preset["system_prompt"],
                "user_prompt_template": deal_preset["user_prompt_template"],
                "is_active": True,
            }
        ],
        "risk_control": dict(DEFAULT_RISK_CONTROL),
        "app_settings": {"locale": "zh-CN"},
    }


async def import_config_bundle(
    session: AsyncSession,
    bundle: ConfigBundle,
    *,
    conflict_strategy: str = "merge_skip",
    sections: list[ConfigSectionName] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    if bundle.schema_version != 1:
        raise ValueError(f"Unsupported config schema_version: {bundle.schema_version}")

    target_sections = list(sections) if sections else list(bundle.sections or ALL_CONFIG_SECTIONS)
    target_sections = [s for s in ALL_CONFIG_SECTIONS if s in target_sections]

    counts: dict[str, ConfigImportSectionCounts] = {
        sec: ConfigImportSectionCounts() for sec in target_sections
    }
    warnings: list[str] = []

    # 1. App Settings
    if "app_settings" in target_sections and bundle.app_settings is not None:
        current_locale = await get_app_locale(session)
        desired_locale = bundle.app_settings.locale
        if desired_locale == current_locale:
            counts["app_settings"].skipped += 1
        elif conflict_strategy == "merge_skip" and current_locale:
            # Update only if overwriting or apply safely when explicitly importing app_settings
            if not dry_run:
                await set_app_locale(session, desired_locale)
            counts["app_settings"].updated += 1
        else:
            if not dry_run:
                await set_app_locale(session, desired_locale)
            counts["app_settings"].updated += 1

    # 2. Risk Control
    if "risk_control" in target_sections and bundle.risk_control is not None:
        normalized_rc = normalize_risk_control(bundle.risk_control.model_dump())
        if not dry_run:
            await save_risk_control_settings(session, normalized_rc)
        counts["risk_control"].updated += 1

    # 2b. Blocklist
    if "blocklist" in target_sections and bundle.blocklist is not None:
        normalized_bl = normalize_blocklist(bundle.blocklist.model_dump())
        if not dry_run:
            await save_blocklist_settings(session, normalized_bl)
        counts["blocklist"].updated += 1

    # 3. Prompts
    if "prompts" in target_sections and bundle.prompts:
        await ensure_default_global_prompt_version(session)
        existing_prompts = list(
            (
                await session.execute(
                    select(PromptVersion).where(PromptVersion.scope == "global")
                )
            )
            .scalars()
            .all()
        )
        max_ver = (
            await session.execute(
                select(func.max(PromptVersion.version)).where(PromptVersion.scope == "global")
            )
        ).scalar() or 0
        next_ver = int(max_ver) + 1
        now = datetime.now(UTC)

        for item in bundle.prompts:
            dup = next(
                (
                    p
                    for p in existing_prompts
                    if p.system_prompt.strip() == item.system_prompt.strip()
                    and p.user_prompt_template.strip() == item.user_prompt_template.strip()
                ),
                None,
            )
            if dup is not None:
                if item.is_active and not dup.is_active and conflict_strategy == "merge_overwrite":
                    if not dry_run:
                        await session.execute(
                            update(PromptVersion)
                            .where(PromptVersion.scope == "global")
                            .values(is_active=False)
                        )
                        dup.is_active = True
                    counts["prompts"].updated += 1
                else:
                    counts["prompts"].skipped += 1
                continue

            if not dry_run:
                if item.is_active:
                    await session.execute(
                        update(PromptVersion)
                        .where(PromptVersion.scope == "global")
                        .values(is_active=False)
                    )
                new_ver = PromptVersion(
                    scope="global",
                    topic_id=None,
                    version=next_ver,
                    name=item.name.strip(),
                    change_note=item.change_note.strip() if item.change_note else None,
                    system_prompt=item.system_prompt.strip(),
                    user_prompt_template=item.user_prompt_template.strip(),
                    is_active=bool(item.is_active),
                    created_at=now,
                )
                session.add(new_ver)
                existing_prompts.append(new_ver)
            next_ver += 1
            counts["prompts"].created += 1

        if not dry_run:
            await session.flush()

    # 4. Topics (resolved first so Schedules can link by topic_name)
    existing_topics = list((await session.execute(select(Topic))).scalars().all())
    topic_by_name: dict[str, Topic] = {t.name: t for t in existing_topics}
    simulated_topic_names: set[str] = set(topic_by_name.keys())
    now = datetime.now(UTC)

    if "topics" in target_sections and bundle.topics:
        for item in bundle.topics:
            tname = item.name.strip()
            cleaned_kw = list(dict.fromkeys(k.strip() for k in item.keywords if k and k.strip()))
            if not cleaned_kw:
                warnings.append(f"主题「{tname}」缺少有效关键词，已跳过。")
                counts["topics"].skipped += 1
                continue

            existing_t = topic_by_name.get(tname)
            if existing_t is not None:
                if conflict_strategy == "merge_skip":
                    counts["topics"].skipped += 1
                    continue
                if not dry_run:
                    existing_t.platform = item.platform.strip().lower()
                    existing_t.keywords_json = cleaned_kw
                    existing_t.connector_mode = item.connector_mode
                    existing_t.max_notes_per_run = item.max_notes_per_run
                    existing_t.search_sort = item.search_sort
                    existing_t.max_note_age_days = item.max_note_age_days
                    existing_t.report_sort_by = item.report_sort_by
                    existing_t.custom_prompt = (
                        item.custom_prompt.strip() if item.custom_prompt else None
                    )
                    existing_t.enabled = item.enabled
                    existing_t.updated_at = now
                counts["topics"].updated += 1
            else:
                if not dry_run:
                    new_t = Topic(
                        name=tname,
                        platform=item.platform.strip().lower(),
                        keywords_json=cleaned_kw,
                        connector_mode=item.connector_mode,
                        schedule_cron=None,
                        schedule_interval_minutes=None,
                        max_notes_per_run=item.max_notes_per_run,
                        search_sort=item.search_sort,
                        max_note_age_days=item.max_note_age_days,
                        report_sort_by=item.report_sort_by,
                        report_schedule_cron=None,
                        custom_prompt=item.custom_prompt.strip() if item.custom_prompt else None,
                        enabled=item.enabled,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(new_t)
                    await session.flush()
                    topic_by_name[tname] = new_t
                simulated_topic_names.add(tname)
                counts["topics"].created += 1

    # 5. Schedules
    synced_jobs: list[ScheduleJob] = []
    if "schedules" in target_sections and bundle.schedules:
        existing_jobs = list((await session.execute(select(ScheduleJob))).scalars().all())
        for item in bundle.schedules:
            jname = item.name.strip()
            raw_names = [n.strip() for n in (item.topic_names or []) if n and n.strip()]
            if not raw_names and item.topic_name and item.topic_name.strip():
                raw_names = [item.topic_name.strip()]

            missing_names = [n for n in raw_names if n not in simulated_topic_names]
            if missing_names:
                warnings.append(
                    f"调度任务「{jname}」关联的主题「{'、'.join(missing_names)}」不存在，已跳过。"
                )
                counts["schedules"].skipped += 1
                continue

            resolved_topic_ids = [
                topic_by_name[n].id for n in raw_names if n in topic_by_name
            ]
            resolved_topic_id = resolved_topic_ids[0] if len(resolved_topic_ids) == 1 else None

            if item.job_type == "crawl" and not raw_names:
                warnings.append(f"采集任务「{jname}」未指定主题名称，已跳过。")
                counts["schedules"].skipped += 1
                continue

            if item.trigger_type == "cron":
                if not item.cron_expr:
                    warnings.append(f"调度任务「{jname}」缺少 Cron 表达式，已跳过。")
                    counts["schedules"].skipped += 1
                    continue
                try:
                    validate_cron_and_timezone(item.cron_expr, item.timezone)
                except ValueError as exc:
                    warnings.append(f"调度任务「{jname}」Cron/时区无效（{exc}），已跳过。")
                    counts["schedules"].skipped += 1
                    continue

            # Idempotency lookup: match by (name, job_type, resolved_topic_ids) in live run,
            # or (name, job_type) in dry-run when topics are newly simulated
            existing_job = next(
                (
                    j
                    for j in existing_jobs
                    if j.name == jname
                    and j.job_type == item.job_type
                    and (
                        j.resolved_topic_ids() == resolved_topic_ids
                        or (dry_run and not resolved_topic_ids)
                    )
                ),
                None,
            )
            if existing_job is not None:
                if conflict_strategy == "merge_skip":
                    counts["schedules"].skipped += 1
                    continue
                if not dry_run:
                    existing_job.topic_id = resolved_topic_id
                    existing_job.topic_ids_json = resolved_topic_ids
                    existing_job.trigger_type = item.trigger_type
                    existing_job.interval_minutes = (
                        item.interval_minutes if item.trigger_type == "interval" else None
                    )
                    existing_job.cron_expr = (
                        item.cron_expr.strip()
                        if item.trigger_type == "cron" and item.cron_expr
                        else None
                    )
                    existing_job.timezone = item.timezone.strip() or "Asia/Shanghai"
                    existing_job.max_notes_per_run = item.max_notes_per_run
                    existing_job.report_days = item.report_days
                    existing_job.include_already_reported = item.include_already_reported
                    existing_job.enabled = item.enabled
                    existing_job.updated_at = now
                    synced_jobs.append(existing_job)
                counts["schedules"].updated += 1
            else:
                if not dry_run:
                    new_job = ScheduleJob(
                        name=jname,
                        job_type=item.job_type,
                        topic_id=resolved_topic_id,
                        topic_ids_json=resolved_topic_ids,
                        trigger_type=item.trigger_type,
                        interval_minutes=(
                            item.interval_minutes if item.trigger_type == "interval" else None
                        ),
                        cron_expr=(
                            item.cron_expr.strip()
                            if item.trigger_type == "cron" and item.cron_expr
                            else None
                        ),
                        timezone=item.timezone.strip() or "Asia/Shanghai",
                        max_notes_per_run=item.max_notes_per_run,
                        report_days=item.report_days,
                        include_already_reported=item.include_already_reported,
                        enabled=item.enabled,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(new_job)
                    await session.flush()
                    existing_jobs.append(new_job)
                    synced_jobs.append(new_job)
                counts["schedules"].created += 1

    if not dry_run:
        risk_cfg = await get_risk_control_settings(session)
        crawl_jitter = int(risk_cfg["schedule_jitter_seconds"]) if risk_cfg["enabled"] else 0
        for job in synced_jobs:
            for tid in job.resolved_topic_ids():
                scheduler_service.remove_topic(tid)
            job.next_run_at = (
                scheduler_service.sync_schedule_job(job, jitter_seconds=crawl_jitter)
                or compute_schedule_next_run(job)
            )
        await session.commit()
    else:
        await session.rollback()

    return {
        "ok": True,
        "dry_run": dry_run,
        "conflict_strategy": conflict_strategy,
        "applied_sections": target_sections,
        "summary": {k: v.model_dump() for k, v in counts.items()},
        "warnings": warnings,
    }
