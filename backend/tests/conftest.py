"""Shared pytest fixtures providing isolated SQLite databases and disabled scheduler."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db_module
from app.config import reset_settings_cache
from app.main import create_app


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    db_file = tmp_path / "test_xhs_radar.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("SERVE_FRONTEND_DIST", "false")
    monkeypatch.setenv("ALLOW_EXTRACTIVE_FALLBACK", "false")
    monkeypatch.setenv("CRAWL_ENABLE_PACING", "false")
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path / "media"))
    reset_settings_cache()
    yield db_file
    reset_settings_cache()


@pytest_asyncio.fixture
async def db_session(_isolate_env: Path) -> AsyncIterator[AsyncSession]:
    db_url = f"sqlite+aiosqlite:///{_isolate_env}"
    await db_module.configure_database(db_url)
    await db_module.init_db()
    async with db_module.AsyncSessionLocal() as session:
        yield session
    await db_module.async_engine.dispose()


@pytest_asyncio.fixture
async def api_client(_isolate_env: Path) -> AsyncIterator[AsyncClient]:
    db_url = f"sqlite+aiosqlite:///{_isolate_env}"
    await db_module.configure_database(db_url)
    await db_module.init_db()

    application = create_app()
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    await db_module.async_engine.dispose()
