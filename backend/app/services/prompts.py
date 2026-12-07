"""Application locale and customizable LLM report prompt management."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import AppSetting, PromptVersion
from app.services.trends import ensure_utc

APP_LOCALE_KEY = "app_locale"
LLM_REPORT_PROMPT_KEY = "llm_report_prompt"

SUPPORTED_LOCALES: tuple[str, ...] = ("zh-CN", "en-US")
DEFAULT_LOCALE = "zh-CN"

DEFAULT_SYSTEM_PROMPT_ZH = (
    "你是 XHS Radar 资深社交媒体趋势分析师。请使用简体中文对提供的主题与候选笔记进行整理分析，"
    "提炼用户最可能感兴趣的核心亮点、共性洞察与可执行建议。\n\n"
    "请严格输出一个合法的 JSON 对象（不要输出多余解释），必须包含以下精确字段：\n"
    "- `executive_summary` (string)：100~200 字的中文执行摘要，概括本期趋势与核心发现；\n"
    "- `key_insights` (list of strings)：0~5 条结构化关键洞察（无明显洞察可返回空数组 `[]`）；\n"
    "- `user_interest_highlights` (list of objects)：高价值重点笔记列表，不设固定篇数要求，坚持“宁缺毋滥、应报尽报”——"
    "若本期无值得推荐的笔记可直接返回空数组 `[]`（0 篇），若高价值笔记较多可全部列出、不设上限。每项必须包含：\n"
    "  - `title` (string)：笔记标题；\n"
    "  - `note_id` (string)：原样保留输入中的 note_id；\n"
    "  - `note_url` (string)：原样保留输入中的 note_url；\n"
    "  - `why_relevant` (string)：推荐理由与亮点提炼；\n"
    "  - `sentiment` (string)：仅限 `'positive'`、`'neutral'` 或 `'negative'`；\n"
    "  - `relevance_score` (float)：0 到 1 之间的相关度评分；\n"
    "- `overall_sentiment` (string)：仅限 `'positive'`、`'mixed'`、`'neutral'` 或 `'negative'`；\n"
    "- `recommended_actions` (list of strings)：0~4 条后续关注或行动建议（无需行动可返回 `[]`）。\n\n"
    "务必原样保留输入中的 `note_id` 和 `note_url`，不得篡改或编造链接。"
)

DEFAULT_USER_PROMPT_TEMPLATE_ZH = (
    "监控主题：{{topic_name}}\n"
    "关注关键词：{{keywords}}\n"
    "统计周期：最近 {{period_days}} 天\n"
    "候选笔记总数：{{note_count}}\n\n"
    "请基于以下去重后的候选笔记进行分析整理：\n"
    "{{notes_list}}"
)

JSON_SCHEMA_GUARDRAIL_ZH = (
    "\n\n【输出格式约束】请务必输出一个合法的 JSON 对象，包含精确键名："
    "`executive_summary` (string)、`key_insights` (list[string])、"
    "`user_interest_highlights` (list[{title, note_id, note_url, why_relevant, sentiment, relevance_score}])、"
    "`overall_sentiment` ('positive'|'mixed'|'neutral'|'negative')、"
    "`recommended_actions` (list[string])。并原样保留输入中的 `note_id` 和 `note_url`。"
)

PROMPT_VARIABLES: list[dict[str, str]] = [
    {
        "name": "topic_name",
        "label_zh": "主题名称",
        "label_en": "Topic Name",
        "description_zh": "当前生成报告的监控主题名称（跨主题简报为“全主题综合简报”）",
        "description_en": "Monitoring topic name (or Cross-Topic Digest)",
    },
    {
        "name": "keywords",
        "label_zh": "关键词列表",
        "label_en": "Keywords",
        "description_zh": "主题配置的检索关键词，多个关键词以顿号或逗号分隔",
        "description_en": "Comma-separated keywords configured for the topic",
    },
    {
        "name": "period_days",
        "label_zh": "统计周期天数",
        "label_en": "Period Days",
        "description_zh": "本次报告覆盖的回溯天数（如 7）",
        "description_en": "Lookback window in days (e.g., 7)",
    },
    {
        "name": "note_count",
        "label_zh": "候选笔记数",
        "label_en": "Note Count",
        "description_zh": "本次纳入分析的去重候选笔记总条数",
        "description_en": "Number of deduplicated candidate notes",
    },
    {
        "name": "notes_list",
        "label_zh": "笔记明细列表",
        "label_en": "Notes List",
        "description_zh": "格式化后的候选笔记列表（含 note_id、标题、发布时间、作者、互动数据、热度分、链接与正文摘要）",
        "description_en": "Formatted candidate notes list with IDs, publish time, metrics, links, and excerpts",
    },
]

PROMPT_PRESETS: list[dict[str, str]] = [
    {
        "id": "default_digest",
        "name_zh": "综合情报简报（默认）",
        "name_en": "Comprehensive Digest (Default)",
        "description_zh": "均衡提炼趋势摘要、高价值笔记亮点、情绪倾向与后续行动建议。",
        "description_en": "Balanced trend brief with highlights, sentiment, and recommended actions.",
        "system_prompt": DEFAULT_SYSTEM_PROMPT_ZH,
        "user_prompt_template": DEFAULT_USER_PROMPT_TEMPLATE_ZH,
    },
    {
        "id": "competitor_deep_dive",
        "name_zh": "深度竞品与选题拆解",
        "name_en": "Competitor & Content Teardown",
        "description_zh": "侧重爆款标题结构、用户痛点、卖点话术与可复用内容选题。",
        "description_en": "Focuses on viral hooks, user pain points, positioning, and reusable angles.",
        "system_prompt": (
            "你是资深小红书内容策略与竞品增长顾问。请使用简体中文深度拆解候选笔记，"
            "重点分析：1) 爆款切入角度与标题钩子；2) 评论/正文高频用户痛点与需求；"
            "3) 可直接复用的选题方向与差异化切入点。\n\n"
            "请严格输出合法 JSON，包含精确键名：`executive_summary`、`key_insights`、"
            "`user_interest_highlights`（每项含 `title`、`note_id`、`note_url`、`why_relevant`、`sentiment`、`relevance_score`）、"
            "`overall_sentiment`、`recommended_actions`。务必原样保留 `note_id` 与 `note_url`。"
        ),
        "user_prompt_template": (
            "竞品/选题监控主题：{{topic_name}}\n"
            "监测关键词：{{keywords}}\n"
            "分析窗口：最近 {{period_days}} 天（共 {{note_count}} 条去重笔记）\n\n"
            "请从“爆款机制 + 用户痛点 + 选题复用建议”三个维度剖析以下笔记：\n"
            "{{notes_list}}"
        ),
    },
    {
        "id": "pitfall_filter",
        "name_zh": "避坑与真实口碑筛选",
        "name_en": "Pitfall & Real Review Filter",
        "description_zh": "自动过滤软广/营销号嫌疑，优先提取真实使用体验、缺点反馈与避坑清单。",
        "description_en": "Filters promotional fluff and highlights authentic experiences, flaws, and warnings.",
        "system_prompt": (
            "你是客观严谨的消费与产品口碑调研员。请使用简体中文梳理候选笔记，"
            "优先识别真实用户反馈、常见翻车点/缺点与购买避坑建议，对明显软广或同质化营销话术在推荐理由中予以标注。\n\n"
            "请严格输出合法 JSON，包含精确键名：`executive_summary`、`key_insights`、"
            "`user_interest_highlights`（每项含 `title`、`note_id`、`note_url`、`why_relevant`、`sentiment`、`relevance_score`）、"
            "`overall_sentiment`、`recommended_actions`。务必原样保留 `note_id` 与 `note_url`。"
        ),
        "user_prompt_template": (
            "口碑排查主题：{{topic_name}}（关键词：{{keywords}}）\n"
            "统计范围：最近 {{period_days}} 天，样本量 {{note_count}} 篇\n\n"
            "请重点提炼真实口碑、争议点与避坑提示：\n"
            "{{notes_list}}"
        ),
    },
    {
        "id": "executive_brief",
        "name_zh": "高管极简速览",
        "name_en": "Executive 60-Second Brief",
        "description_zh": "极致精炼，适合飞书/钉钉群推送，30 秒内掌握核心结论与 Top 笔记链接。",
        "description_en": "Ultra-concise format optimized for IM bot cards and rapid executive reading.",
        "system_prompt": (
            "你是高效的情报简报编辑。请使用极简、高信息密度的简体中文进行总结："
            "`executive_summary` 控制在 80 字以内；`key_insights` 每条不超过 35 字；"
            "`user_interest_highlights` 坚持宁缺毋滥、不设固定篇数限制（无高价值内容可返回 `[]`，高价值较多可全部列出），推荐理由一针见血。\n\n"
            "请严格输出合法 JSON，包含精确键名：`executive_summary`、`key_insights`、"
            "`user_interest_highlights`（每项含 `title`、`note_id`、`note_url`、`why_relevant`、`sentiment`、`relevance_score`）、"
            "`overall_sentiment`、`recommended_actions`。务必原样保留 `note_id` 与 `note_url`。"
        ),
        "user_prompt_template": (
            "简报主题：{{topic_name}} | 关键词：{{keywords}} | 近 {{period_days}} 天 | {{note_count}} 篇笔记\n\n"
            "{{notes_list}}"
        ),
    },
    {
        "id": "deal_hunter",
        "name_zh": "时效羊毛与优惠速报",
        "name_en": "Timely Deals & Promos Radar",
        "description_zh": "专为港卡、话费充值、银行/支付立减等时效优惠打造，自动过滤陈年老汇总与广告，提炼可实操优惠与门槛。",
        "description_en": "Built for time-sensitive deals (HK bank cards, top-ups, discounts); filters stale summaries and highlights actionable terms.",
        "system_prompt": (
            "你是精明且高度注重时效性的优惠羊毛筛选官。请使用简体中文分析候选笔记，重点参考每篇笔记的「发布时间」与正文细节。\n"
            "严格过滤以下低价值内容：1) 纯科普教程、长期通用攻略、年度大汇总；2) 明显过期的历史活动；3) 纯引流拉新/中介广告贴。\n"
            "在 `user_interest_highlights` 中，不设固定篇数要求，坚持“宁缺毋滥、应报尽报”："
            "如果本期没有真正近期可实操的优惠，请直接返回空数组 `[]`（0 篇，绝不硬凑）；如果优质新羊毛很多，可全部列出、不设上限。"
            "每篇的 `why_relevant` 按固定结构写清：\n"
            "【优惠力度】+【银行/平台与参与路径】+【门槛/名额与截止时间（未标明则写“未标明”）】。\n"
            "如果本期笔记全是老旧汇总或无明确可薅羊毛，请在 `executive_summary` 开头明确说明“【本期无高价值新羊毛】”，"
            "此时 `key_insights` 和 `recommended_actions` 也可精简或返回 `[]`。\n\n"
            "请严格输出合法 JSON，包含精确键名：`executive_summary`、`key_insights`、"
            "`user_interest_highlights`（每项含 `title`、`note_id`、`note_url`、`why_relevant`、`sentiment`、`relevance_score`）、"
            "`overall_sentiment`、`recommended_actions`。务必原样保留 `note_id` 与 `note_url`。"
        ),
        "user_prompt_template": (
            "羊毛监控主题：{{topic_name}}（关键词：{{keywords}}）\n"
            "统计窗口：最近 {{period_days}} 天，共 {{note_count}} 篇去重候选笔记\n\n"
            "请结合发布时间优先筛选最新、可实操的优惠情报：\n"
            "{{notes_list}}"
        ),
    },
]

_PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def render_prompt_template(template: str, variables: dict[str, str]) -> str:
    """Safely substitute `{{var}}` placeholders without failing on JSON braces."""

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return variables.get(key, match.group(0))

    return _PLACEHOLDER_PATTERN.sub(_replace, template)


async def get_app_locale(session: AsyncSession) -> str:
    row = await session.get(AppSetting, APP_LOCALE_KEY)
    if row and isinstance(row.value_json, dict):
        loc = row.value_json.get("locale")
        if loc in SUPPORTED_LOCALES:
            return str(loc)
    return DEFAULT_LOCALE


async def set_app_locale(session: AsyncSession, locale: str) -> str:
    if locale not in SUPPORTED_LOCALES:
        raise ValueError(f"Unsupported locale: {locale}")
    now = datetime.now(UTC)
    row = await session.get(AppSetting, APP_LOCALE_KEY)
    if row is None:
        row = AppSetting(key=APP_LOCALE_KEY, value_json={"locale": locale}, updated_at=now)
        session.add(row)
    else:
        row.value_json = {"locale": locale}
        row.updated_at = now
    await session.commit()
    return locale


def _version_to_dict(ver: PromptVersion) -> dict[str, Any]:
    return {
        "id": ver.id,
        "scope": ver.scope,
        "topic_id": ver.topic_id,
        "version": ver.version,
        "name": ver.name,
        "change_note": ver.change_note,
        "system_prompt": ver.system_prompt,
        "user_prompt_template": ver.user_prompt_template,
        "is_active": ver.is_active,
        "created_at": ensure_utc(ver.created_at) or datetime.now(UTC),
    }


async def ensure_default_global_prompt_version(session: AsyncSession) -> PromptVersion:
    """Ensure at least v1 default global prompt exists in `prompt_versions`, migrating legacy AppSetting if present."""
    existing = (
        await session.execute(
            select(PromptVersion)
            .where(PromptVersion.scope == "global")
            .order_by(PromptVersion.version.desc())
        )
    ).scalars().all()

    if existing:
        active = next((v for v in existing if v.is_active), None)
        if active is None:
            existing[0].is_active = True
            await session.commit()
            await session.refresh(existing[0])
            return existing[0]
        return active

    now = datetime.now(UTC)
    legacy_row = await session.get(AppSetting, LLM_REPORT_PROMPT_KEY)
    legacy_sys = ""
    legacy_user = ""
    if legacy_row and isinstance(legacy_row.value_json, dict):
        legacy_sys = str(legacy_row.value_json.get("system_prompt") or "").strip()
        legacy_user = str(legacy_row.value_json.get("user_prompt_template") or "").strip()

    has_legacy_custom = bool(legacy_sys or legacy_user) and (
        (legacy_sys and legacy_sys != DEFAULT_SYSTEM_PROMPT_ZH)
        or (legacy_user and legacy_user != DEFAULT_USER_PROMPT_TEMPLATE_ZH)
    )

    v1 = PromptVersion(
        scope="global",
        topic_id=None,
        version=1,
        name="系统内置默认模板",
        change_note="初始默认简体中文结构化简报模板",
        system_prompt=DEFAULT_SYSTEM_PROMPT_ZH,
        user_prompt_template=DEFAULT_USER_PROMPT_TEMPLATE_ZH,
        is_active=not has_legacy_custom,
        created_at=now,
    )
    session.add(v1)
    await session.flush()

    if has_legacy_custom:
        v2 = PromptVersion(
            scope="global",
            topic_id=None,
            version=2,
            name="已迁移的自定义模板",
            change_note="从早期配置自动迁移",
            system_prompt=legacy_sys or DEFAULT_SYSTEM_PROMPT_ZH,
            user_prompt_template=legacy_user or DEFAULT_USER_PROMPT_TEMPLATE_ZH,
            is_active=True,
            created_at=now,
        )
        session.add(v2)
        await session.commit()
        await session.refresh(v2)
        return v2

    await session.commit()
    await session.refresh(v1)
    return v1


async def list_prompt_versions(
    session: AsyncSession,
    *,
    scope: str = "global",
    topic_id: int | None = None,
) -> list[dict[str, Any]]:
    if scope == "global":
        await ensure_default_global_prompt_version(session)
    stmt = (
        select(PromptVersion)
        .where(PromptVersion.scope == scope)
        .order_by(PromptVersion.version.desc(), PromptVersion.id.desc())
    )
    if topic_id is not None:
        stmt = stmt.where(PromptVersion.topic_id == topic_id)
    rows = list((await session.execute(stmt)).scalars().all())
    return [_version_to_dict(v) for v in rows]


async def get_prompt_settings(session: AsyncSession) -> dict[str, Any]:
    active = await ensure_default_global_prompt_version(session)
    versions = await list_prompt_versions(session, scope="global")
    is_custom = (
        active.system_prompt != DEFAULT_SYSTEM_PROMPT_ZH
        or active.user_prompt_template != DEFAULT_USER_PROMPT_TEMPLATE_ZH
    )
    return {
        "active_version_id": active.id,
        "active_version": active.version,
        "active_version_name": active.name,
        "active_change_note": active.change_note,
        "system_prompt": active.system_prompt,
        "user_prompt_template": active.user_prompt_template,
        "is_custom": is_custom,
        "default_system_prompt": DEFAULT_SYSTEM_PROMPT_ZH,
        "default_user_prompt_template": DEFAULT_USER_PROMPT_TEMPLATE_ZH,
        "variables": PROMPT_VARIABLES,
        "presets": PROMPT_PRESETS,
        "versions": versions,
        "updated_at": ensure_utc(active.created_at),
    }


async def save_prompt_settings(
    session: AsyncSession,
    *,
    system_prompt: str,
    user_prompt_template: str,
    name: str | None = None,
    change_note: str | None = None,
) -> dict[str, Any]:
    sys_clean = system_prompt.strip()
    user_clean = user_prompt_template.strip()
    if not sys_clean:
        raise ValueError("system_prompt cannot be empty")
    if not user_clean:
        raise ValueError("user_prompt_template cannot be empty")

    await ensure_default_global_prompt_version(session)
    max_ver = (
        await session.execute(
            select(func.max(PromptVersion.version)).where(PromptVersion.scope == "global")
        )
    ).scalar() or 0
    next_ver = int(max_ver) + 1

    await session.execute(
        update(PromptVersion)
        .where(PromptVersion.scope == "global")
        .values(is_active=False)
    )
    now = datetime.now(UTC)
    ver_name = (name or "").strip() or f"自定义版本 v{next_ver}"
    ver_note = (change_note or "").strip() or None
    new_ver = PromptVersion(
        scope="global",
        topic_id=None,
        version=next_ver,
        name=ver_name,
        change_note=ver_note,
        system_prompt=sys_clean,
        user_prompt_template=user_clean,
        is_active=True,
        created_at=now,
    )
    session.add(new_ver)
    await session.commit()
    return await get_prompt_settings(session)


async def activate_prompt_version(session: AsyncSession, version_id: int) -> dict[str, Any]:
    ver = await session.get(PromptVersion, version_id)
    if ver is None:
        raise LookupError(f"Prompt version {version_id} not found")
    await session.execute(
        update(PromptVersion)
        .where(PromptVersion.scope == ver.scope)
        .values(is_active=False)
    )
    ver.is_active = True
    await session.commit()
    return await get_prompt_settings(session)


async def delete_prompt_version(session: AsyncSession, version_id: int) -> None:
    ver = await session.get(PromptVersion, version_id)
    if ver is None:
        raise LookupError(f"Prompt version {version_id} not found")
    if ver.is_active:
        raise ValueError("不能删除当前正在生效的提示词版本，请先切换其他版本")
    await session.delete(ver)
    await session.commit()


async def reset_prompt_settings(session: AsyncSession) -> dict[str, Any]:
    await ensure_default_global_prompt_version(session)
    default_v1 = (
        await session.execute(
            select(PromptVersion).where(
                PromptVersion.scope == "global",
                PromptVersion.version == 1,
                PromptVersion.system_prompt == DEFAULT_SYSTEM_PROMPT_ZH,
                PromptVersion.user_prompt_template == DEFAULT_USER_PROMPT_TEMPLATE_ZH,
            )
        )
    ).scalar_one_or_none()

    if default_v1 is not None:
        await session.execute(
            update(PromptVersion)
            .where(PromptVersion.scope == "global")
            .values(is_active=False)
        )
        default_v1.is_active = True
        await session.commit()
        return await get_prompt_settings(session)

    return await save_prompt_settings(
        session,
        system_prompt=DEFAULT_SYSTEM_PROMPT_ZH,
        user_prompt_template=DEFAULT_USER_PROMPT_TEMPLATE_ZH,
        name="恢复默认模板",
        change_note="恢复为系统内置简体中文默认提示词",
    )
