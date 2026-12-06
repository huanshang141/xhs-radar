"""OpenClaw-style AssistantSkill abstractions and built-in XHS Radar skills."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Note, Topic
from app.services.trends import compute_trends


@dataclass(slots=True)
class SkillContext:
    session: AsyncSession
    user_id: str = "default_user"
    scene: str = "chat"


class AssistantSkill(ABC):
    """Protocol for modular skills executable by AssistantOrchestrator."""

    name: str
    description: str
    input_schema: dict[str, Any]

    @abstractmethod
    async def execute(
        self,
        params: dict[str, Any],
        context: SkillContext,
    ) -> dict[str, Any]:
        """Execute the skill and return structured output."""


class SearchSavedNotesSkill(AssistantSkill):
    name = "search_saved_notes"
    description = "Search deduplicated saved notes in XHS Radar by keyword or phrase."
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Search keyword or phrase"},
            "limit": {"type": "integer", "default": 5},
        },
        "required": ["query"],
    }

    async def execute(
        self,
        params: dict[str, Any],
        context: SkillContext,
    ) -> dict[str, Any]:
        query = str(params.get("query") or "").strip()
        limit = int(params.get("limit") or 5)
        stmt = select(Note)
        if query:
            like = f"%{query}%"
            stmt = stmt.where(
                or_(
                    Note.title.ilike(like),
                    Note.content.ilike(like),
                    Note.author_name.ilike(like),
                )
            )
        stmt = stmt.order_by(Note.latest_heat_score.desc()).limit(limit)
        notes = list((await context.session.execute(stmt)).scalars().all())
        return {
            "count": len(notes),
            "notes": [
                {
                    "id": n.id,
                    "title": n.title,
                    "note_url": n.note_url,
                    "heat_score": n.latest_heat_score,
                    "likes": n.latest_likes,
                }
                for n in notes
            ],
        }


class TopicTrendBriefSkill(AssistantSkill):
    name = "topic_trend_brief"
    description = "Summarize heat trend metrics and rising notes across topics."
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "topic_id": {"type": "integer", "nullable": True},
            "days": {"type": "integer", "default": 14},
        },
    }

    async def execute(
        self,
        params: dict[str, Any],
        context: SkillContext,
    ) -> dict[str, Any]:
        topic_id = params.get("topic_id")
        days = int(params.get("days") or 14)
        trends = await compute_trends(
            context.session,
            topic_id=int(topic_id) if topic_id is not None else None,
            days=days,
            bucket="day",
        )
        return {
            "summary_metrics": trends.summary_metrics.model_dump(),
            "top_keywords": [k.model_dump() for k in trends.keyword_breakdown[:5]],
            "rising_notes": [
                {"id": n.id, "title": n.title, "heat_score": n.latest_heat_score, "url": n.note_url}
                for n in trends.rising_notes[:5]
            ],
        }


class TriggerTopicCrawlSkill(AssistantSkill):
    name = "trigger_topic_crawl"
    description = "Trigger an on-demand crawl run for a configured topic."
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {
            "topic_id": {"type": "integer"},
        },
    }

    async def execute(
        self,
        params: dict[str, Any],
        context: SkillContext,
    ) -> dict[str, Any]:
        from app.services.crawler import crawl_topic_by_id

        topic_id = params.get("topic_id")
        if topic_id is None:
            stmt = select(Topic).where(Topic.enabled.is_(True)).order_by(Topic.id.asc()).limit(1)
            topic = (await context.session.execute(stmt)).scalar_one_or_none()
            if topic is None:
                return {"triggered": False, "error": "No enabled topic found"}
            topic_id = topic.id

        run, new_notes, updated_notes = await crawl_topic_by_id(
            context.session, int(topic_id), trigger_type="manual"
        )
        return {
            "triggered": True,
            "run_id": run.id,
            "topic_id": run.topic_id,
            "status": run.status,
            "new_notes": new_notes,
            "updated_notes": updated_notes,
        }
