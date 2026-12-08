"""Pydantic request/response schemas and secret-masking helpers."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Query
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from app.services.curl_parser import parse_cookie_dict


def _empty_str_to_none(value: Any) -> Any:
    if isinstance(value, str) and value.strip() == "":
        return None
    return value


OptionalQueryInt = Annotated[int | None, BeforeValidator(_empty_str_to_none), Query()]
OptionalQueryFloat = Annotated[float | None, BeforeValidator(_empty_str_to_none), Query()]
OptionalQueryBool = Annotated[bool | None, BeforeValidator(_empty_str_to_none), Query()]
OptionalQueryStr = Annotated[str | None, BeforeValidator(_empty_str_to_none), Query()]


def redact_webhook_url(url: str) -> str:
    """Redact query tokens and path-embedded webhook secrets from a URL."""
    masked = re.sub(
        r"([?&](?:access_token|token|key|secret|sign|password)=)([^&]+)",
        r"\1****",
        url,
        flags=re.IGNORECASE,
    )
    # Slack-style /services/<T>/<B>/<SECRET>
    masked = re.sub(
        r"(/services/)[^/\s]+/[^/\s]+/[^/\s?#]+",
        r"\1****/****/****",
        masked,
    )
    # Feishu / generic /hook/<token> or /hooks/<token>
    masked = re.sub(
        r"(/(?:hook|hooks)/)[^/\s?#]+",
        r"\1****",
        masked,
    )
    # Discord / generic /webhooks/<id>/<token>
    masked = re.sub(
        r"(/webhooks/[^/\s?#]+/)[^/\s?#]+",
        r"\1****",
        masked,
    )
    return masked


def redact_sensitive_text(text: str) -> str:
    """Redact URLs, tokens, and secrets from exception messages before storing/returning."""
    redacted = redact_webhook_url(text)
    redacted = re.sub(
        r"((?:access_token|token|key|secret|password|sign)=)([^\s&'\"]+)",
        r"\1****",
        redacted,
        flags=re.IGNORECASE,
    )
    return redacted


def _validate_optional_cron(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    from apscheduler.triggers.cron import CronTrigger

    try:
        CronTrigger.from_crontab(text, timezone=UTC)
    except ValueError as exc:
        raise ValueError(f"Invalid 5-field cron expression {text!r}: {exc}") from exc
    return text


def mask_secret(value: str | None) -> str:
    if not value:
        return ""
    s = str(value).strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return f"{s[:3]}****{s[-4:]}"


def mask_cookie_preview(cookie_str: str | None) -> str:
    if not cookie_str or not cookie_str.strip():
        return ""
    parsed = parse_cookie_dict(cookie_str)
    if parsed:
        keys = list(parsed.keys())
        preview = ", ".join(f"{k}=***" for k in keys[:5])
        if len(keys) > 5:
            preview += f" (+{len(keys) - 5} more)"
        return preview
    return mask_secret(cookie_str)


def mask_channel_config(config_json: dict[str, Any] | None) -> dict[str, Any]:
    if not config_json:
        return {}
    masked: dict[str, Any] = {}
    sensitive_keys = {"password", "secret", "token", "api_key", "webhook_secret", "pass"}
    for key, value in config_json.items():
        key_l = str(key).lower()
        if key_l in sensitive_keys and value:
            masked[key] = mask_secret(str(value))
        elif key_l == "url" and isinstance(value, str):
            masked[key] = redact_webhook_url(value)
        elif key_l == "headers" and isinstance(value, dict):
            masked[key] = {
                hk: mask_secret(str(hv))
                if any(s in str(hk).lower() for s in ("auth", "token", "secret", "key"))
                else hv
                for hk, hv in value.items()
            }
        else:
            masked[key] = value
    return masked


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Health & Overview
# ---------------------------------------------------------------------------


class HealthResponse(APIModel):
    status: str
    db: str
    scheduler: str
    version: str


class SystemAlertOut(APIModel):
    id: str
    severity: Literal["error", "warning"]
    category: str
    title: str
    message: str
    action_path: str
    occurred_at: datetime


# ---------------------------------------------------------------------------
# Topics & Crawl Runs
# ---------------------------------------------------------------------------


class TopicCreate(APIModel):
    name: str = Field(min_length=1, max_length=120)
    platform: str = Field(default="xiaohongshu", min_length=1, max_length=40)
    keywords: list[str] = Field(min_length=1)
    connector_mode: Literal["live_api", "fixture", "rss_stub"] = "live_api"
    schedule_cron: str | None = None
    schedule_interval_minutes: int | None = Field(default=360, ge=5)
    max_notes_per_run: int = Field(default=20, ge=1, le=100)
    search_sort: Literal["general", "time_descending", "popularity_descending"] = "general"
    max_note_age_days: int | None = Field(default=None, ge=1, le=365)
    report_sort_by: Literal["heat", "recent"] = "heat"
    report_schedule_cron: str | None = "0 9 * * *"
    custom_prompt: str | None = None
    enabled: bool = True

    @field_validator("keywords")
    @classmethod
    def _clean_keywords(cls, value: list[str]) -> list[str]:
        cleaned = [kw.strip() for kw in value if kw and kw.strip()]
        if not cleaned:
            raise ValueError("keywords must contain at least one non-empty string")
        return list(dict.fromkeys(cleaned))

    @field_validator("schedule_cron", "report_schedule_cron", mode="before")
    @classmethod
    def _validate_crons(cls, value: Any) -> str | None:
        return _validate_optional_cron(value)


class TopicUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    platform: str | None = Field(default=None, min_length=1, max_length=40)
    keywords: list[str] | None = None
    connector_mode: Literal["live_api", "fixture", "rss_stub"] | None = None
    schedule_cron: str | None = None
    schedule_interval_minutes: int | None = Field(default=None, ge=5)
    max_notes_per_run: int | None = Field(default=None, ge=1, le=100)
    search_sort: Literal["general", "time_descending", "popularity_descending"] | None = None
    max_note_age_days: int | None = Field(default=None, ge=1, le=365)
    report_sort_by: Literal["heat", "recent"] | None = None
    report_schedule_cron: str | None = None
    custom_prompt: str | None = None
    enabled: bool | None = None

    @field_validator("keywords")
    @classmethod
    def _clean_keywords(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [kw.strip() for kw in value if kw and kw.strip()]
        if not cleaned:
            raise ValueError("keywords must contain at least one non-empty string")
        return list(dict.fromkeys(cleaned))

    @field_validator("schedule_cron", "report_schedule_cron", mode="before")
    @classmethod
    def _validate_crons(cls, value: Any) -> str | None:
        return _validate_optional_cron(value)


class TopicOut(APIModel):
    id: int
    name: str
    platform: str
    keywords: list[str]
    connector_mode: str
    schedule_cron: str | None
    schedule_interval_minutes: int | None
    max_notes_per_run: int
    search_sort: str = "general"
    max_note_age_days: int | None = None
    report_sort_by: str = "heat"
    report_schedule_cron: str | None
    custom_prompt: str | None = None
    enabled: bool
    last_run_at: datetime | None
    next_run_at: datetime | None
    note_count: int = 0
    schedule_count: int = 0
    created_at: datetime
    updated_at: datetime


class CrawlRunOut(APIModel):
    id: int
    topic_id: int
    topic_name: str | None = None
    platform: str
    trigger_type: str
    status: str
    notes_fetched: int
    notes_new: int
    notes_updated: int
    error_message: str | None
    started_at: datetime
    finished_at: datetime | None


class TriggerRunResponse(APIModel):
    run: CrawlRunOut
    new_notes: int
    updated_notes: int


class DeleteResponse(APIModel):
    deleted: bool = True
    id: int


# ---------------------------------------------------------------------------
# Platform Credentials
# ---------------------------------------------------------------------------


class CredentialCreate(APIModel):
    name: str = Field(min_length=1, max_length=120)
    platform: str = Field(default="xiaohongshu", min_length=1, max_length=40)
    auth_type: Literal["cookie", "curl", "playwright_storage", "api_token", "qr_login"] | None = None
    raw_input: str | None = None
    cookie_str: str | None = None
    headers_json: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class CredentialUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    platform: str | None = Field(default=None, min_length=1, max_length=40)
    auth_type: Literal["cookie", "curl", "playwright_storage", "api_token", "qr_login"] | None = None
    raw_input: str | None = None
    cookie_str: str | None = None
    headers_json: dict[str, Any] | None = None
    is_active: bool | None = None


class PlatformCredentialOut(APIModel):
    id: int
    name: str
    platform: str
    auth_type: str
    cookie_preview: str
    header_keys: list[str]
    is_active: bool
    status: str
    last_verified_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


class CredentialVerifyResponse(APIModel):
    credential: PlatformCredentialOut
    valid: bool
    status: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class XhsQrStartRequest(APIModel):
    name: str | None = Field(default=None, max_length=120)


class XhsQrSessionOut(APIModel):
    session_id: str
    status: Literal["pending", "scanned", "confirmed", "expired", "error"]
    qr_image_data_url: str
    expires_in_seconds: int
    expires_at: datetime
    message: str
    nickname: str | None = None
    credential_id: int | None = None
    credential: PlatformCredentialOut | None = None


# ---------------------------------------------------------------------------
# LLM Providers
# ---------------------------------------------------------------------------


class LLMProviderCreate(APIModel):
    name: str = Field(min_length=1, max_length=120)
    provider_type: Literal["openai_compat", "anthropic_compat"] = "openai_compat"
    base_url: str = Field(min_length=1, max_length=512)
    api_key: str = Field(min_length=1)
    model: str = Field(min_length=1, max_length=120)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=2048, ge=64, le=32768)
    timeout_seconds: float = Field(default=120.0, ge=10.0, le=600.0)
    is_active: bool = False


class LLMProviderUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    provider_type: Literal["openai_compat", "anthropic_compat"] | None = None
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    api_key: str | None = Field(default=None, min_length=1)
    model: str | None = Field(default=None, min_length=1, max_length=120)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=64, le=32768)
    timeout_seconds: float | None = Field(default=None, ge=10.0, le=600.0)
    is_active: bool | None = None


class LLMProviderOut(APIModel):
    id: int
    name: str
    provider_type: str
    base_url: str
    api_key_masked: str
    model: str
    temperature: float
    max_tokens: int
    timeout_seconds: float = 120.0
    is_active: bool
    last_tested_at: datetime | None
    last_test_status: str | None
    created_at: datetime
    updated_at: datetime


class LLMProviderTestResponse(APIModel):
    ok: bool
    latency_ms: float
    model: str
    reply_preview: str | None = None
    error: str | None = None


# ---------------------------------------------------------------------------
# Notification Channels
# ---------------------------------------------------------------------------


class ChannelCreate(APIModel):
    name: str = Field(min_length=1, max_length=120)
    channel_type: Literal["email_smtp", "webhook"]
    webhook_format: Literal["generic", "feishu", "dingtalk", "wecom", "slack"] | None = None
    config_json: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class ChannelUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    channel_type: Literal["email_smtp", "webhook"] | None = None
    webhook_format: Literal["generic", "feishu", "dingtalk", "wecom", "slack"] | None = None
    config_json: dict[str, Any] | None = None
    enabled: bool | None = None


class ChannelOut(APIModel):
    id: int
    name: str
    channel_type: str
    webhook_format: str | None
    config_masked: dict[str, Any]
    enabled: bool
    last_sent_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


class ChannelTestRequest(APIModel):
    dry_run: bool = True


class ChannelTestResponse(APIModel):
    ok: bool
    dry_run: bool
    channel_type: str
    preview: dict[str, Any] | None = None
    error: str | None = None


# ---------------------------------------------------------------------------
# Notes & Snapshots
# ---------------------------------------------------------------------------


class NoteImageOut(APIModel):
    index: int
    url: str
    mime_type: str
    size_bytes: int
    source_url: str | None = None


class NoteOut(APIModel):
    id: int
    platform: str
    platform_note_id: str
    primary_topic_id: int | None
    topic_ids: list[int] = Field(default_factory=list)
    matched_keywords: list[str] = Field(default_factory=list)
    title: str
    content: str
    note_type: str
    author_id: str | None
    author_name: str | None
    note_url: str
    cover_url: str | None
    image_urls: list[str] = Field(default_factory=list)
    local_images: list[NoteImageOut] = Field(default_factory=list)
    top_comments: list[dict[str, Any]] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    published_at: datetime | None
    latest_likes: int
    latest_collects: int
    latest_comments: int
    latest_shares: int
    latest_heat_score: float
    heat_delta: float
    first_seen_at: datetime
    last_seen_at: datetime
    last_reported_at: datetime | None


class NoteSnapshotOut(APIModel):
    id: int
    note_id: int
    crawl_run_id: int | None
    keyword: str | None
    likes: int
    collects: int
    comments: int
    shares: int
    heat_score: float
    captured_at: datetime


class NotesListResponse(APIModel):
    items: list[NoteOut]
    total: int
    limit: int
    offset: int


class NoteDetailResponse(APIModel):
    note: NoteOut
    snapshots: list[NoteSnapshotOut]


# ---------------------------------------------------------------------------
# Trends
# ---------------------------------------------------------------------------


class TrendBucketPoint(APIModel):
    bucket: str
    note_count: int
    snapshot_count: int
    avg_heat_score: float
    max_heat_score: float
    total_engagement: int


class KeywordTrendItem(APIModel):
    keyword: str
    note_count: int
    avg_heat_score: float
    max_heat_score: float


class TrendSummaryMetrics(APIModel):
    total_notes: int
    avg_heat_score: float
    top_heat_score: float
    avg_heat_delta: float


class TrendsResponse(APIModel):
    series: list[TrendBucketPoint]
    keyword_breakdown: list[KeywordTrendItem]
    rising_notes: list[NoteOut]
    summary_metrics: TrendSummaryMetrics


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


class ReportItemOut(APIModel):
    note_id: int
    title: str
    note_url: str
    heat_score: float
    rank: int
    reason: str | None = None


class ReportOut(APIModel):
    id: int
    topic_id: int | None
    topic_name: str | None = None
    title: str
    period_start: datetime
    period_end: datetime
    llm_provider_name: str | None
    llm_model: str | None
    prompt_version_id: int | None = None
    prompt_version_label: str | None = None
    summary_markdown: str
    structured_json: dict[str, Any]
    note_count: int
    dispatch_status: str
    dispatch_log: list[dict[str, Any]]
    items: list[ReportItemOut] | None = None
    created_at: datetime


class ReportGenerateRequest(APIModel):
    topic_id: int | None = None
    days: int = Field(default=7, ge=1, le=365)
    include_already_reported: bool = False
    include_images: bool = True
    include_comments: bool = False
    channel_ids: list[int] | None = None
    dry_run: bool = False
    allow_extractive_fallback: bool = False
    custom_prompt_override: str | None = None


class ReportDispatchRequest(APIModel):
    channel_ids: list[int] | None = None
    dry_run: bool = False


class ReportDispatchResponse(APIModel):
    report: ReportOut
    results: list[dict[str, Any]]


class ReportTaskOut(APIModel):
    id: int
    topic_id: int | None
    topic_name: str
    status: Literal["queued", "running", "completed", "failed"] | str
    stage: str
    progress: int
    message: str | None
    days: int
    include_already_reported: bool
    include_images: bool = True
    include_comments: bool = False
    dry_run: bool
    allow_extractive_fallback: bool
    report_id: int | None
    note_count: int
    llm_provider_name: str | None
    llm_model: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    updated_at: datetime


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


class OverviewResponse(APIModel):
    total_notes: int
    active_topics: int
    total_runs: int
    total_reports: int
    avg_heat_score: float
    recent_runs: list[CrawlRunOut]
    top_notes: list[NoteOut]
    active_llm: LLMProviderOut | None
    active_credential: PlatformCredentialOut | None


class LLMUsageDailyOut(APIModel):
    date: str
    reports: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    images_sent: int = 0


class LLMUsageModelOut(APIModel):
    model: str
    reports: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class LLMUsageAnalyticsResponse(APIModel):
    days: int
    total_reports: int = 0
    reports_with_usage: int = 0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_tokens: int = 0
    total_images_sent: int = 0
    total_images_resized: int = 0
    by_model: list[LLMUsageModelOut] = Field(default_factory=list)
    daily: list[LLMUsageDailyOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Extensions (Assistant & Hy-Memory)
# ---------------------------------------------------------------------------


class MemoryItemOut(APIModel):
    id: int
    user_id: str
    scene: str
    layer: str
    mode: str
    content: str
    metadata: dict[str, Any]
    expires_at: datetime | None
    created_at: datetime


class MemoryCreateRequest(APIModel):
    user_id: str = Field(default="default_user", min_length=1, max_length=128)
    content: str = Field(min_length=1)
    scene: Literal["chat", "working", "coding"] = "chat"
    layer: str = "L2_FACT"
    mode: Literal["lite", "pro", "ultra"] = "pro"
    metadata: dict[str, Any] = Field(default_factory=dict)
    expires_at: datetime | None = None


class MemoryListResponse(APIModel):
    items: list[MemoryItemOut]


class AssistantQueryRequest(APIModel):
    query: str = Field(min_length=1)
    user_id: str = Field(default="default_user", min_length=1, max_length=128)
    scene: Literal["chat", "working", "coding"] = "chat"


class AssistantQueryResponse(APIModel):
    answer: str
    skill_used: str | None = None
    recalled_memories: list[dict[str, Any]] = Field(default_factory=list)
    result: dict[str, Any] = Field(default_factory=dict)


class ExtensionStatusResponse(APIModel):
    connectors: list[dict[str, Any]]
    llm_adapters: list[str]
    notification_channels: list[str]
    memory_backend: Literal["hy_memory_sdk", "local_sqlite"]
    memory_modes: list[str]
    scenes: list[str]
    skills: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# App Settings & Custom LLM Prompt Configuration
# ---------------------------------------------------------------------------


class AppSettingsOut(APIModel):
    locale: Literal["zh-CN", "en-US"]
    supported_locales: list[str]


class AppSettingsUpdate(APIModel):
    locale: Literal["zh-CN", "en-US"]


class PromptVariableOut(APIModel):
    name: str
    label_zh: str
    label_en: str
    description_zh: str
    description_en: str


class PromptPresetOut(APIModel):
    id: str
    name_zh: str
    name_en: str
    description_zh: str
    description_en: str
    system_prompt: str
    user_prompt_template: str


class PromptVersionOut(APIModel):
    id: int
    scope: str
    topic_id: int | None = None
    version: int
    name: str
    change_note: str | None = None
    system_prompt: str
    user_prompt_template: str
    is_active: bool
    created_at: datetime


class PromptSettingsOut(APIModel):
    active_version_id: int | None = None
    active_version: int = 1
    active_version_name: str = "系统内置默认模板"
    active_change_note: str | None = None
    system_prompt: str
    user_prompt_template: str
    is_custom: bool
    default_system_prompt: str
    default_user_prompt_template: str
    variables: list[PromptVariableOut]
    presets: list[PromptPresetOut]
    versions: list[PromptVersionOut] = Field(default_factory=list)
    updated_at: datetime | None = None


class PromptSettingsUpdate(APIModel):
    system_prompt: str = Field(min_length=1)
    user_prompt_template: str = Field(min_length=1)
    name: str | None = Field(default=None, max_length=120)
    change_note: str | None = Field(default=None, max_length=255)


class PromptPreviewRequest(APIModel):
    system_prompt: str | None = None
    user_prompt_template: str | None = None
    topic_id: int | None = None
    topic_custom_prompt: str | None = None
    custom_prompt_override: str | None = None
    days: int = Field(default=7, ge=1, le=365)


class PromptPreviewResponse(APIModel):
    system_prompt: str
    user_prompt: str
    sample_note_count: int
    used_real_notes: bool


# ---------------------------------------------------------------------------
# Decoupled Schedule Jobs & Cron Preview
# ---------------------------------------------------------------------------


class ScheduleJobCreate(APIModel):
    name: str = Field(min_length=1, max_length=120)
    job_type: Literal["crawl", "report"] = "crawl"
    topic_id: int | None = None
    topic_ids: list[int] | None = None
    trigger_type: Literal["interval", "cron"] = "interval"
    interval_minutes: int | None = Field(default=360, ge=5, le=43200)
    cron_expr: str | None = None
    timezone: str = Field(default="Asia/Shanghai", min_length=1, max_length=64)
    max_notes_per_run: int | None = Field(default=None, ge=1, le=100)
    report_days: int = Field(default=7, ge=1, le=365)
    include_already_reported: bool = False
    enabled: bool = True

    @field_validator("cron_expr", mode="before")
    @classmethod
    def _validate_job_cron(cls, value: Any) -> str | None:
        return _validate_optional_cron(value)


class ScheduleJobUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    job_type: Literal["crawl", "report"] | None = None
    topic_id: int | None = None
    topic_ids: list[int] | None = None
    trigger_type: Literal["interval", "cron"] | None = None
    interval_minutes: int | None = Field(default=None, ge=5, le=43200)
    cron_expr: str | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    max_notes_per_run: int | None = Field(default=None, ge=1, le=100)
    report_days: int | None = Field(default=None, ge=1, le=365)
    include_already_reported: bool | None = None
    enabled: bool | None = None

    @field_validator("cron_expr", mode="before")
    @classmethod
    def _validate_job_cron(cls, value: Any) -> str | None:
        return _validate_optional_cron(value)


class ScheduleJobOut(APIModel):
    id: int
    name: str
    job_type: str
    topic_id: int | None
    topic_name: str | None = None
    topic_ids: list[int] = Field(default_factory=list)
    topic_names: list[str] = Field(default_factory=list)
    trigger_type: str
    interval_minutes: int | None
    cron_expr: str | None
    timezone: str
    max_notes_per_run: int | None
    report_days: int
    include_already_reported: bool
    enabled: bool
    human_schedule_zh: str
    human_schedule_en: str
    last_run_at: datetime | None
    next_run_at: datetime | None
    last_status: str | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


class ScheduleRunResponse(APIModel):
    job: ScheduleJobOut
    detail: dict[str, Any]


class CronPreviewRequest(APIModel):
    cron_expr: str = Field(min_length=1, max_length=64)
    timezone: str = Field(default="Asia/Shanghai", min_length=1, max_length=64)
    count: int = Field(default=5, ge=1, le=10)


class CronPreviewResponse(APIModel):
    valid: bool
    cron_expr: str
    timezone: str
    description_zh: str
    description_en: str
    next_runs: list[str]
    error: str | None = None


# ---------------------------------------------------------------------------
# Crawl Risk Control & Cooldown
# ---------------------------------------------------------------------------


class RiskControlSettingsPayload(APIModel):
    enabled: bool = True
    keyword_delay_min_sec: float = Field(default=8.0, ge=0.0, le=120.0)
    keyword_delay_max_sec: float = Field(default=15.0, ge=0.0, le=180.0)
    detail_delay_min_sec: float = Field(default=4.0, ge=0.0, le=120.0)
    detail_delay_max_sec: float = Field(default=9.0, ge=0.0, le=180.0)
    max_detail_fetches_per_run: int = Field(default=10, ge=1, le=100)
    inter_topic_cooldown_sec: float = Field(default=20.0, ge=0.0, le=600.0)
    rate_limit_cooldown_minutes: int = Field(default=60, ge=5, le=1440)
    schedule_jitter_seconds: int = Field(default=180, ge=0, le=3600)
    skip_existing_detail_fetch: bool = True


class RiskControlPresetOut(APIModel):
    id: str
    name_zh: str
    name_en: str
    description_zh: str
    description_en: str
    settings: RiskControlSettingsPayload


class RiskControlSettingsUpdate(RiskControlSettingsPayload):
    pass


class RiskControlSettingsOut(RiskControlSettingsPayload):
    cooldown_active: bool = False
    cooldown_until: datetime | None = None
    cooldown_remaining_seconds: int = 0
    last_trigger_reason: str | None = None
    last_trigger_at: datetime | None = None
    presets: list[RiskControlPresetOut] = Field(default_factory=list)
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# Configuration Import / Export Bundle (v1)
# ---------------------------------------------------------------------------


ConfigSectionName = Literal["topics", "schedules", "prompts", "risk_control", "blocklist", "app_settings"]


class BlocklistSettingsPayload(APIModel):
    enabled: bool = True
    blocked_authors: list[str] = Field(default_factory=list)
    blocked_keywords: list[str] = Field(default_factory=list)


class BlocklistSettingsOut(BlocklistSettingsPayload):
    updated_at: datetime | None = None


class BlocklistAuthorAddRequest(APIModel):
    author: str = Field(min_length=1, max_length=120)


class ConfigExportTopic(APIModel):
    name: str = Field(min_length=1, max_length=120)
    platform: str = Field(default="xiaohongshu", min_length=1, max_length=40)
    keywords: list[str] = Field(min_length=1)
    connector_mode: Literal["live_api", "fixture", "rss_stub"] = "live_api"
    max_notes_per_run: int = Field(default=20, ge=1, le=100)
    search_sort: Literal["general", "time_descending", "popularity_descending"] = "general"
    max_note_age_days: int | None = Field(default=None, ge=1, le=365)
    report_sort_by: Literal["heat", "recent"] = "heat"
    custom_prompt: str | None = None
    enabled: bool = True


class ConfigExportSchedule(APIModel):
    name: str = Field(min_length=1, max_length=120)
    job_type: Literal["crawl", "report"] = "crawl"
    topic_name: str | None = None
    topic_names: list[str] = Field(default_factory=list)
    trigger_type: Literal["interval", "cron"] = "cron"
    interval_minutes: int | None = Field(default=None, ge=5, le=43200)
    cron_expr: str | None = None
    timezone: str = Field(default="Asia/Shanghai", min_length=1, max_length=64)
    max_notes_per_run: int | None = Field(default=None, ge=1, le=100)
    report_days: int = Field(default=7, ge=1, le=365)
    include_already_reported: bool = False
    enabled: bool = True


class ConfigExportPrompt(APIModel):
    name: str = Field(min_length=1, max_length=120)
    change_note: str | None = Field(default=None, max_length=255)
    system_prompt: str = Field(min_length=1)
    user_prompt_template: str = Field(min_length=1)
    is_active: bool = False


class ConfigExportAppSettings(APIModel):
    locale: Literal["zh-CN", "en-US"] = "zh-CN"


class ConfigBundle(APIModel):
    schema_version: int = 1
    app: str = "xhs-radar"
    exported_at: datetime | None = None
    includes_secrets: bool = False
    sections: list[ConfigSectionName] = Field(
        default_factory=lambda: ["topics", "schedules", "prompts", "risk_control", "app_settings"]
    )
    topics: list[ConfigExportTopic] = Field(default_factory=list)
    schedules: list[ConfigExportSchedule] = Field(default_factory=list)
    prompts: list[ConfigExportPrompt] = Field(default_factory=list)
    risk_control: RiskControlSettingsPayload | None = None
    blocklist: BlocklistSettingsPayload | None = None
    app_settings: ConfigExportAppSettings | None = None


class ConfigImportRequest(APIModel):
    bundle: ConfigBundle
    conflict_strategy: Literal["merge_skip", "merge_overwrite"] = "merge_skip"
    sections: list[ConfigSectionName] | None = None
    dry_run: bool = False


class ConfigImportSectionCounts(APIModel):
    created: int = 0
    updated: int = 0
    skipped: int = 0


class ConfigImportResultOut(APIModel):
    ok: bool = True
    dry_run: bool = False
    conflict_strategy: str
    applied_sections: list[ConfigSectionName]
    summary: dict[str, ConfigImportSectionCounts]
    warnings: list[str] = Field(default_factory=list)
