"""Aggregated API v1 router."""

from fastapi import APIRouter

from app.api.v1 import (
    channels,
    credentials,
    extensions,
    health,
    notes,
    providers,
    reports,
    runs,
    schedules,
    settings,
    topics,
    trends,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(topics.router)
api_v1_router.include_router(schedules.router)
api_v1_router.include_router(runs.router)
api_v1_router.include_router(credentials.router)
api_v1_router.include_router(providers.router)
api_v1_router.include_router(channels.router)
api_v1_router.include_router(notes.router)
api_v1_router.include_router(trends.router)
api_v1_router.include_router(reports.router)
api_v1_router.include_router(extensions.router)
api_v1_router.include_router(settings.router)

root_router = APIRouter()
root_router.include_router(health.router)
root_router.include_router(api_v1_router)
