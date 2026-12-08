"""Application settings loaded from environment variables and optional .env file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = REPO_ROOT / "data" / "xhs_radar.db"
DEFAULT_MEDIA_DIR = REPO_ROOT / "data" / "media"
DEFAULT_FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "XHS Radar"
    APP_VERSION: str = "0.1.0"

    DATABASE_URL: str = f"sqlite+aiosqlite:///{DEFAULT_DB_PATH}"

    HOST: str = "127.0.0.1"
    PORT: int = 8000
    LOG_LEVEL: str = "INFO"

    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )

    SERVE_FRONTEND_DIST: bool = False
    FRONTEND_DIST_DIR: str = str(DEFAULT_FRONTEND_DIST)

    ENABLE_SCHEDULER: bool = True
    ALLOW_EXTRACTIVE_FALLBACK: bool = False
    CRAWL_ENABLE_PACING: bool = True

    XHS_SIGN_FORMAT: str = "xys"
    HTTP_TIMEOUT_SECONDS: float = 30.0
    LLM_TIMEOUT_SECONDS: float = 120.0

    # Local note media storage and multimodal report limits
    MEDIA_DIR: str = str(DEFAULT_MEDIA_DIR)
    DOWNLOAD_NOTE_IMAGES: bool = True
    MAX_IMAGES_PER_NOTE_DOWNLOAD: int = 9
    MAX_IMAGE_FILE_BYTES: int = 10 * 1024 * 1024
    REPORT_MAX_IMAGES_PER_NOTE: int = 6
    REPORT_MAX_TOTAL_IMAGES: int = 40
    LLM_IMAGE_MAX_DIMENSION: int = 4096
    REPORT_MAX_COMMENT_NOTES: int = 5
    REPORT_MAX_COMMENTS_PER_NOTE: int = 8

    # Optional Hy-Memory SDK configuration
    MEMORY_LLM_BASE_URL: str | None = None
    MEMORY_LLM_API_KEY: str | None = None
    MEMORY_LLM_MODEL: str | None = None
    MEMORY_EMBEDDER_BASE_URL: str | None = None
    MEMORY_EMBEDDER_API_KEY: str | None = None
    MEMORY_EMBEDDER_MODEL: str | None = None

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                import json

                parsed = json.loads(stripped)
                return [str(item).strip() for item in parsed if str(item).strip()]
            return [part.strip() for part in stripped.split(",") if part.strip()]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        return ["http://localhost:5173", "http://127.0.0.1:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
