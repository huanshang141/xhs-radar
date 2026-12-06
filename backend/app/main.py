"""FastAPI application entrypoint, lifespan management, CORS, and optional SPA static serving."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import root_router
from app.config import get_settings
from app.db import async_engine, init_db
from app.services.report_tasks import shutdown_report_tasks
from app.services.scheduler import scheduler_service
from app.services.xhs_qr_auth import xhs_qr_auth_service

settings = get_settings()
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await init_db()
    await scheduler_service.start()
    try:
        yield
    finally:
        await xhs_qr_auth_service.shutdown()
        await shutdown_report_tasks()
        await scheduler_service.shutdown()
        await async_engine.dispose()


def create_app() -> FastAPI:
    cfg = get_settings()
    application = FastAPI(
        title=cfg.APP_NAME,
        version=cfg.APP_VERSION,
        lifespan=lifespan,
    )

    if cfg.CORS_ORIGINS:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.CORS_ORIGINS,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    application.include_router(root_router)

    if cfg.SERVE_FRONTEND_DIST:
        dist_dir = Path(cfg.FRONTEND_DIST_DIR).resolve()
        index_html = dist_dir / "index.html"
        if dist_dir.is_dir() and index_html.is_file():
            assets_dir = dist_dir / "assets"
            if assets_dir.is_dir():
                application.mount(
                    "/assets",
                    StaticFiles(directory=str(assets_dir)),
                    name="frontend_assets",
                )

            excluded_prefixes = ("api", "healthz", "docs", "openapi.json", "redoc")

            @application.get("/{full_path:path}", include_in_schema=False)
            async def spa_fallback(full_path: str) -> FileResponse:
                clean_path = full_path.lstrip("/")
                first_segment = clean_path.split("/", 1)[0]
                if first_segment in excluded_prefixes:
                    raise HTTPException(status_code=404, detail="Not Found")

                if clean_path:
                    candidate = (dist_dir / clean_path).resolve()
                    if candidate.is_relative_to(dist_dir) and candidate.is_file():
                        return FileResponse(candidate)

                return FileResponse(index_html)

    return application


app = create_app()
