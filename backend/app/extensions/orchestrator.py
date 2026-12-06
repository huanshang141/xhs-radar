"""Personal assistant skill registry and orchestrator with Hy-Memory recall/writeback."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.extensions.assistant_skill import (
    AssistantSkill,
    SearchSavedNotesSkill,
    SkillContext,
    TopicTrendBriefSkill,
    TriggerTopicCrawlSkill,
)
from app.extensions.hy_memory_adapter import HyMemorySdkAdapter
from app.extensions.memory_base import MemoryScene, MemoryStore


class SkillRegistry:
    def __init__(self) -> None:
        self._skills: dict[str, AssistantSkill] = {}

    def register(self, skill: AssistantSkill) -> None:
        self._skills[skill.name] = skill

    def get(self, name: str) -> AssistantSkill | None:
        return self._skills.get(name)

    def list_skills(self) -> list[dict[str, Any]]:
        return [
            {
                "name": skill.name,
                "description": skill.description,
                "input_schema": skill.input_schema,
            }
            for skill in self._skills.values()
        ]


def build_default_skill_registry() -> SkillRegistry:
    registry = SkillRegistry()
    registry.register(SearchSavedNotesSkill())
    registry.register(TopicTrendBriefSkill())
    registry.register(TriggerTopicCrawlSkill())
    return registry


class AssistantOrchestrator:
    """Retrieves memory context, routes to an AssistantSkill, and writes back episodic memory."""

    def __init__(
        self,
        *,
        memory_store: MemoryStore | None = None,
        skill_registry: SkillRegistry | None = None,
    ) -> None:
        self.memory_store = memory_store or HyMemorySdkAdapter()
        self.skill_registry = skill_registry or build_default_skill_registry()

    def _select_skill(self, query: str) -> tuple[str, dict[str, Any]]:
        q_lower = query.lower()
        if any(tok in q_lower for tok in ("trend", "heat", "趋势", "热度", "统计")):
            return "topic_trend_brief", {"days": 14}
        if any(tok in q_lower for tok in ("crawl", "fetch", "抓取", "立即运行", "采集")):
            return "trigger_topic_crawl", {}
        # Strip conversational filler for note search
        cleaned = query.strip()
        for prefix in ("search ", "find ", "搜索", "查找", "看看"):
            if cleaned.lower().startswith(prefix):
                cleaned = cleaned[len(prefix) :].strip()
                break
        return "search_saved_notes", {"query": cleaned, "limit": 5}

    async def handle_query(
        self,
        *,
        query: str,
        session: AsyncSession,
        user_id: str = "default_user",
        scene: MemoryScene = "chat",
    ) -> dict[str, Any]:
        recalled = await self.memory_store.recall(
            user_id=user_id,
            query=query,
            scene=scene,
            limit=5,
        )

        skill_name, params = self._select_skill(query)
        skill = self.skill_registry.get(skill_name)
        result: dict[str, Any] = {}
        if skill is not None:
            ctx = SkillContext(session=session, user_id=user_id, scene=scene)
            result = await skill.execute(params, ctx)

        # Fallback: if search with full query returned 0, try broad top notes
        if skill_name == "search_saved_notes" and result.get("count", 0) == 0:
            skill_obj = self.skill_registry.get("search_saved_notes")
            if skill_obj is not None:
                result = await skill_obj.execute(
                    {"query": "", "limit": 5},
                    SkillContext(session=session, user_id=user_id, scene=scene),
                )

        if skill_name == "topic_trend_brief":
            metrics = result.get("summary_metrics", {})
            answer = (
                f"Trend brief across {metrics.get('total_notes', 0)} notes: "
                f"avg heat {metrics.get('avg_heat_score', 0)}, "
                f"top heat {metrics.get('top_heat_score', 0)}."
            )
        elif skill_name == "trigger_topic_crawl":
            if result.get("triggered"):
                answer = (
                    f"Triggered crawl run #{result.get('run_id')} "
                    f"(status={result.get('status')}, new={result.get('new_notes')}, "
                    f"updated={result.get('updated_notes')})."
                )
            else:
                answer = str(result.get("error") or "Could not trigger crawl.")
        else:
            notes = result.get("notes") or []
            if notes:
                top_titles = "; ".join(
                    f"{n.get('title') or n.get('id')} (heat {n.get('heat_score')})"
                    for n in notes[:3]
                )
                answer = f"Found {len(notes)} matching saved notes: {top_titles}."
            else:
                answer = "No matching saved notes found yet."

        # Write back episodic interaction memory
        await self.memory_store.remember(
            user_id=user_id,
            content=f"User asked: {query} -> {answer}",
            scene=scene,
            layer="L1_RAW",
            mode="pro",
            metadata={"skill_used": skill_name},
        )

        return {
            "answer": answer,
            "skill_used": skill_name,
            "recalled_memories": [m.model_dump(mode="json") for m in recalled],
            "result": result,
        }
