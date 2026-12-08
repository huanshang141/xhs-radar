"""SQLAlchemy ORM models for XHS Radar."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    desc,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UTCDateTime


def utcnow() -> datetime:
    return datetime.now(UTC)


class Topic(Base):
    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    platform: Mapped[str] = mapped_column(String(40), nullable=False, default="xiaohongshu")
    keywords_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    connector_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="live_api")
    schedule_cron: Mapped[str | None] = mapped_column(String(64), nullable=True)
    schedule_interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True, default=360)
    max_notes_per_run: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    search_sort: Mapped[str] = mapped_column(String(32), nullable=False, default="general")
    max_note_age_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    report_sort_by: Mapped[str] = mapped_column(String(24), nullable=False, default="heat")
    report_schedule_cron: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default="0 9 * * *"
    )
    custom_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    crawl_runs: Mapped[list[CrawlRun]] = relationship(
        back_populates="topic", cascade="all, delete-orphan"
    )
    topic_notes: Mapped[list[TopicNote]] = relationship(
        back_populates="topic", cascade="all, delete-orphan"
    )
    schedule_jobs: Mapped[list[ScheduleJob]] = relationship(
        back_populates="topic", cascade="all, delete-orphan"
    )


class PlatformCredential(Base):
    __tablename__ = "platform_credentials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    platform: Mapped[str] = mapped_column(String(40), nullable=False, default="xiaohongshu")
    auth_type: Mapped[str] = mapped_column(String(32), nullable=False, default="cookie")
    cookie_str: Mapped[str | None] = mapped_column(Text, nullable=True)
    headers_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="unverified")
    last_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class LLMProvider(Base):
    __tablename__ = "llm_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    provider_type: Mapped[str] = mapped_column(String(32), nullable=False, default="openai_compat")
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    api_key: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.2)
    max_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=2048)
    timeout_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=120.0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_tested_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_test_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class NotificationChannel(Base):
    __tablename__ = "notification_channels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    channel_type: Mapped[str] = mapped_column(String(32), nullable=False)
    webhook_format: Mapped[str | None] = mapped_column(String(32), nullable=True)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class CrawlRun(Base):
    __tablename__ = "crawl_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[str] = mapped_column(String(40), nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="running")
    notes_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes_new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    topic: Mapped[Topic] = relationship(back_populates="crawl_runs")


class Note(Base):
    __tablename__ = "notes"
    __table_args__ = (
        UniqueConstraint("platform", "platform_note_id", name="uq_notes_platform_note_id"),
        Index("ix_notes_primary_topic_heat", "primary_topic_id", desc("latest_heat_score")),
        Index("ix_notes_last_seen_at", desc("last_seen_at")),
        Index("ix_notes_last_reported_at", "last_reported_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(40), nullable=False)
    platform_note_id: Mapped[str] = mapped_column(String(128), nullable=False)
    primary_topic_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="SET NULL"), nullable=True
    )
    matched_keywords_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    title: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    note_type: Mapped[str] = mapped_column(String(24), nullable=False, default="normal")
    author_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    author_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    note_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    xsec_token: Mapped[str | None] = mapped_column(String(512), nullable=True)
    cover_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    image_urls_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    local_images_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    top_comments_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    tags_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    latest_likes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latest_collects: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latest_comments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latest_shares: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latest_heat_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    heat_delta: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    last_reported_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    raw_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    snapshots: Mapped[list[NoteSnapshot]] = relationship(
        back_populates="note", cascade="all, delete-orphan"
    )
    topic_links: Mapped[list[TopicNote]] = relationship(
        back_populates="note", cascade="all, delete-orphan"
    )


class TopicNote(Base):
    __tablename__ = "topic_notes"
    __table_args__ = (
        UniqueConstraint("topic_id", "note_id", name="uq_topic_notes_topic_note"),
        Index("ix_topic_notes_topic_reported", "topic_id", "last_reported_at"),
        Index("ix_topic_notes_note_id", "note_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="CASCADE"), nullable=False
    )
    note_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("notes.id", ondelete="CASCADE"), nullable=False
    )
    matched_keywords_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    first_matched_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    last_matched_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    last_reported_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    topic: Mapped[Topic] = relationship(back_populates="topic_notes")
    note: Mapped[Note] = relationship(back_populates="topic_links")


class NoteSnapshot(Base):
    __tablename__ = "note_snapshots"
    __table_args__ = (Index("ix_note_snapshots_note_captured", "note_id", desc("captured_at")),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    note_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("notes.id", ondelete="CASCADE"), nullable=False
    )
    crawl_run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("crawl_runs.id", ondelete="SET NULL"), nullable=True
    )
    keyword: Mapped[str | None] = mapped_column(String(255), nullable=True)
    likes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    collects: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    comments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shares: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    heat_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    note: Mapped[Note] = relationship(back_populates="snapshots")


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    period_start: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    period_end: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    llm_provider_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    prompt_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("prompt_versions.id", ondelete="SET NULL"), nullable=True
    )
    prompt_version_label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    summary_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    structured_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    note_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dispatch_status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    dispatch_log_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    items: Mapped[list[ReportItem]] = relationship(
        back_populates="report", cascade="all, delete-orphan", order_by="ReportItem.rank"
    )


class ReportItem(Base):
    __tablename__ = "report_items"
    __table_args__ = (UniqueConstraint("report_id", "note_id", name="uq_report_items_report_note"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("reports.id", ondelete="CASCADE"), nullable=False
    )
    note_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("notes.id", ondelete="CASCADE"), nullable=False
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    report: Mapped[Report] = relationship(back_populates="items")
    note: Mapped[Note] = relationship()


class AssistantMemoryRecord(Base):
    __tablename__ = "assistant_memory_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, default="default_user")
    scene: Mapped[str] = mapped_column(String(24), nullable=False, default="chat")
    layer: Mapped[str] = mapped_column(String(24), nullable=False, default="L2_FACT")
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="pro")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class PromptVersion(Base):
    __tablename__ = "prompt_versions"
    __table_args__ = (
        Index("ix_prompt_versions_scope_active", "scope", "is_active"),
        Index("ix_prompt_versions_scope_version", "scope", desc("version")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(String(24), nullable=False, default="global")
    topic_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="CASCADE"), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    change_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    user_prompt_template: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class ScheduleJob(Base):
    __tablename__ = "schedule_jobs"
    __table_args__ = (
        Index("ix_schedule_jobs_topic_enabled", "topic_id", "enabled"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    job_type: Mapped[str] = mapped_column(String(24), nullable=False, default="crawl")
    topic_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="CASCADE"), nullable=True
    )
    topic_ids_json: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    trigger_type: Mapped[str] = mapped_column(String(16), nullable=False, default="interval")
    interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True, default=360)
    cron_expr: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Shanghai")
    max_notes_per_run: Mapped[int | None] = mapped_column(Integer, nullable=True)
    report_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    include_already_reported: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    topic: Mapped[Topic | None] = relationship(back_populates="schedule_jobs")

    def resolved_topic_ids(self) -> list[int]:
        raw = self.topic_ids_json or []
        ids: list[int] = []
        for item in raw:
            try:
                tid = int(item)
            except (TypeError, ValueError):
                continue
            if tid > 0 and tid not in ids:
                ids.append(tid)
        if not ids and self.topic_id is not None:
            ids.append(int(self.topic_id))
        return ids


class ReportGenerationTask(Base):
    __tablename__ = "report_generation_tasks"
    __table_args__ = (
        Index("ix_report_tasks_status_created", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="SET NULL"), nullable=True, index=True
    )
    topic_name: Mapped[str] = mapped_column(String(160), nullable=False, default="全主题综合简报")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued", index=True)
    stage: Mapped[str] = mapped_column(String(64), nullable=False, default="queued")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    include_already_reported: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    include_images: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    include_comments: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_extractive_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    custom_prompt_override: Mapped[str | None] = mapped_column(Text, nullable=True)
    channel_ids_json: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    report_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("reports.id", ondelete="SET NULL"), nullable=True, index=True
    )
    note_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    llm_provider_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )
