"""Database engine, SQLite pragmas, UTCDateTime type, and session management."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import DateTime, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator

from app.config import get_settings


class UTCDateTime(TypeDecorator[datetime]):
    """Store datetimes as UTC in SQLite and always return timezone-aware UTC datetimes."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class Base(DeclarativeBase):
    pass


def _ensure_sqlite_parent_dir(database_url: str) -> None:
    url = make_url(database_url)
    if url.drivername.startswith("sqlite") and url.database and url.database != ":memory:":
        db_path = Path(url.database)
        if not db_path.is_absolute():
            db_path = Path.cwd() / db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)


def _normalize_async_url(database_url: str) -> str:
    if database_url.startswith("sqlite:///"):
        return database_url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
    return database_url


def _attach_sqlite_pragmas(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA busy_timeout=5000;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
        finally:
            cursor.close()


def create_engine_and_sessionmaker(
    database_url: str | None = None,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    url = _normalize_async_url(database_url or get_settings().DATABASE_URL)
    _ensure_sqlite_parent_dir(url)

    connect_args: dict[str, Any] = {}
    if url.startswith("sqlite"):
        connect_args["timeout"] = 30.0

    engine = create_async_engine(
        url,
        echo=False,
        future=True,
        connect_args=connect_args,
    )
    if url.startswith("sqlite"):
        _attach_sqlite_pragmas(engine)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    return engine, session_factory


async_engine, AsyncSessionLocal = create_engine_and_sessionmaker()


async def configure_database(database_url: str) -> None:
    """Reconfigure module-level engine and sessionmaker (primarily for tests/CLI)."""
    global async_engine, AsyncSessionLocal
    await async_engine.dispose()
    async_engine, AsyncSessionLocal = create_engine_and_sessionmaker(database_url)


async def init_db(engine: AsyncEngine | None = None) -> None:
    """Create all tables if they do not exist and apply idempotent column migrations."""
    import app.models.entities  # noqa: F401  Ensure all ORM models are registered on Base.metadata

    target_engine = engine or async_engine
    async with target_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if conn.dialect.name == "sqlite":
            cols = await conn.execute(text("PRAGMA table_info(topics)"))
            col_names = {row[1] for row in cols.fetchall()}
            if "custom_prompt" not in col_names:
                await conn.execute(text("ALTER TABLE topics ADD COLUMN custom_prompt TEXT"))
            if "search_sort" not in col_names:
                await conn.execute(
                    text("ALTER TABLE topics ADD COLUMN search_sort VARCHAR(32) NOT NULL DEFAULT 'general'")
                )
            if "max_note_age_days" not in col_names:
                await conn.execute(text("ALTER TABLE topics ADD COLUMN max_note_age_days INTEGER"))
            if "report_sort_by" not in col_names:
                await conn.execute(
                    text("ALTER TABLE topics ADD COLUMN report_sort_by VARCHAR(24) NOT NULL DEFAULT 'heat'")
                )

            rep_cols = await conn.execute(text("PRAGMA table_info(reports)"))
            rep_col_names = {row[1] for row in rep_cols.fetchall()}
            if "prompt_version_id" not in rep_col_names:
                await conn.execute(text("ALTER TABLE reports ADD COLUMN prompt_version_id INTEGER"))
            if "prompt_version_label" not in rep_col_names:
                await conn.execute(
                    text("ALTER TABLE reports ADD COLUMN prompt_version_label VARCHAR(120)")
                )

            llm_cols = await conn.execute(text("PRAGMA table_info(llm_providers)"))
            llm_col_names = {row[1] for row in llm_cols.fetchall()}
            if "timeout_seconds" not in llm_col_names:
                await conn.execute(
                    text(
                        "ALTER TABLE llm_providers ADD COLUMN timeout_seconds FLOAT NOT NULL DEFAULT 120.0"
                    )
                )

            note_cols = await conn.execute(text("PRAGMA table_info(notes)"))
            note_col_names = {row[1] for row in note_cols.fetchall()}
            if "image_urls_json" not in note_col_names:
                await conn.execute(
                    text("ALTER TABLE notes ADD COLUMN image_urls_json TEXT NOT NULL DEFAULT '[]'")
                )
            if "local_images_json" not in note_col_names:
                await conn.execute(
                    text("ALTER TABLE notes ADD COLUMN local_images_json TEXT NOT NULL DEFAULT '[]'")
                )
            if "top_comments_json" not in note_col_names:
                await conn.execute(
                    text("ALTER TABLE notes ADD COLUMN top_comments_json TEXT NOT NULL DEFAULT '[]'")
                )

            rt_cols = await conn.execute(text("PRAGMA table_info(report_generation_tasks)"))
            rt_col_names = {row[1] for row in rt_cols.fetchall()}
            if "include_images" not in rt_col_names:
                await conn.execute(
                    text(
                        "ALTER TABLE report_generation_tasks ADD COLUMN include_images BOOLEAN NOT NULL DEFAULT 1"
                    )
                )
            if "include_comments" not in rt_col_names:
                await conn.execute(
                    text(
                        "ALTER TABLE report_generation_tasks ADD COLUMN include_comments BOOLEAN NOT NULL DEFAULT 0"
                    )
                )

            sj_cols = await conn.execute(text("PRAGMA table_info(schedule_jobs)"))
            sj_col_names = {row[1] for row in sj_cols.fetchall()}
            if "topic_ids_json" not in sj_col_names:
                await conn.execute(
                    text("ALTER TABLE schedule_jobs ADD COLUMN topic_ids_json TEXT NOT NULL DEFAULT '[]'")
                )


async def get_db() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        yield session


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def db_health_check() -> bool:
    async with AsyncSessionLocal() as session:
        result = await session.execute(text("SELECT 1"))
        return result.scalar() == 1
