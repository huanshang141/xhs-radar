"""Base LLM adapter contracts and structured summary schema."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field


class LLMError(Exception):
    """Raised when an LLM provider call fails."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class TopicSummaryOutput(BaseModel):
    executive_summary: str
    key_insights: list[str] = Field(default_factory=list)
    user_interest_highlights: list[dict[str, Any]] = Field(default_factory=list)
    overall_sentiment: str = "neutral"
    recommended_actions: list[str] = Field(default_factory=list)


class LLMProviderAdapter(ABC):
    """Abstract interface for OpenAI-compatible, Anthropic-compatible, and custom LLM adapters."""

    provider_type: str
    last_usage: dict[str, int] | None = None

    @abstractmethod
    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        json_mode: bool = False,
    ) -> str:
        """Execute a chat completion and return the assistant text response."""

    @abstractmethod
    async def health_check(self) -> dict[str, Any]:
        """Run a lightweight completion probe and return latency/reply status."""
