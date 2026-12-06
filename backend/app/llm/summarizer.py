"""Topic summarization orchestration, structured JSON extraction, and Markdown rendering."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import UTC
from typing import Any
from zoneinfo import ZoneInfo

from app.llm.base import LLMError, LLMProviderAdapter, TopicSummaryOutput
from app.models.entities import Note
from app.services.prompts import (
    DEFAULT_SYSTEM_PROMPT_ZH,
    DEFAULT_USER_PROMPT_TEMPLATE_ZH,
    JSON_SCHEMA_GUARDRAIL_ZH,
    render_prompt_template,
)


def extract_json_payload(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object from raw text, including fenced ```json blocks."""
    text = raw_text.strip()
    if not text:
        raise ValueError("Empty LLM response")

    # 1. Direct JSON parse
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 2. Fenced code block ```json ... ``` or ``` ... ```
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence_match:
        parsed = json.loads(fence_match.group(1))
        if isinstance(parsed, dict):
            return parsed

    # 3. First outermost {...} object
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("Could not locate valid JSON object in LLM response")


_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def _fmt_local_dt(dt: Any) -> str:
    if dt is None:
        return "未知"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(_SHANGHAI_TZ).strftime("%Y-%m-%d %H:%M")


class TopicSummarizer:
    """Formats notes for LLM summarization, validates structured output, and renders Markdown."""

    def format_notes_block(self, notes: Sequence[Note]) -> str:
        note_lines: list[str] = []
        for idx, note in enumerate(notes[:30], start=1):
            excerpt = (note.content or "").strip().replace("\n", " ")[:400]
            tags = ", ".join(note.tags_json or [])
            pub_str = _fmt_local_dt(note.published_at)
            seen_str = _fmt_local_dt(note.first_seen_at)
            note_lines.append(
                f"{idx}. [note_id={note.platform_note_id}] "
                f"标题: {note.title or '(无标题)'} | "
                f"发布时间: {pub_str} | "
                f"首次发现: {seen_str} | "
                f"作者: {note.author_name or '未知'} | "
                f"点赞: {note.latest_likes}, 收藏: {note.latest_collects}, "
                f"评论: {note.latest_comments}, 分享: {note.latest_shares}, "
                f"热度分: {note.latest_heat_score} | "
                f"标签: {tags or '-'} | "
                f"链接: {note.note_url} | "
                f"正文摘要: {excerpt or '(无正文)'}"
            )
        return "\n".join(note_lines)

    def build_messages(
        self,
        topic_name: str,
        notes: Sequence[Note],
        *,
        system_prompt: str | None = None,
        user_prompt_template: str | None = None,
        topic_custom_prompt: str | None = None,
        custom_prompt_override: str | None = None,
        keywords: Sequence[str] | None = None,
        period_days: int = 7,
    ) -> list[dict[str, str]]:
        notes_block = self.format_notes_block(notes)

        sys_text = (system_prompt or "").strip() or DEFAULT_SYSTEM_PROMPT_ZH
        if topic_custom_prompt and topic_custom_prompt.strip():
            sys_text = f"{sys_text}\n\n【本主题专属分析要求】\n{topic_custom_prompt.strip()}"
        if custom_prompt_override and custom_prompt_override.strip():
            sys_text = f"{sys_text}\n\n【本次报告临时指令】\n{custom_prompt_override.strip()}"

        if "user_interest_highlights" not in sys_text or "executive_summary" not in sys_text:
            sys_text = f"{sys_text}{JSON_SCHEMA_GUARDRAIL_ZH}"

        kw_list: list[str] = [str(k).strip() for k in (keywords or []) if str(k).strip()]
        if not kw_list:
            seen_kw: list[str] = []
            for n in notes:
                for kw in n.matched_keywords_json or []:
                    if kw not in seen_kw:
                        seen_kw.append(kw)
            kw_list = seen_kw

        tpl = (user_prompt_template or "").strip() or DEFAULT_USER_PROMPT_TEMPLATE_ZH
        user_text = render_prompt_template(
            tpl,
            {
                "topic_name": topic_name,
                "keywords": "、".join(kw_list) if kw_list else topic_name,
                "period_days": str(period_days),
                "note_count": str(len(notes)),
                "notes_list": notes_block,
            },
        )
        return [
            {"role": "system", "content": sys_text},
            {"role": "user", "content": user_text},
        ]

    def extractive_fallback_summary(
        self,
        topic_name: str,
        notes: Sequence[Note],
        *,
        locale: str = "zh-CN",
    ) -> TopicSummaryOutput:
        sorted_notes = sorted(
            notes, key=lambda n: n.latest_heat_score, reverse=True
        )
        top_notes = sorted_notes[:5]
        avg_heat = (
            round(sum(n.latest_heat_score for n in notes) / len(notes), 2)
            if notes
            else 0.0
        )
        is_zh = locale != "en-US"
        highlights: list[dict[str, Any]] = []
        for idx, note in enumerate(top_notes):
            score = round(max(0.5, 0.95 - idx * 0.08), 2)
            highlights.append(
                {
                    "title": note.title or (f"笔记 {note.platform_note_id}" if is_zh else f"Note {note.platform_note_id}"),
                    "note_id": note.platform_note_id,
                    "note_url": note.note_url,
                    "why_relevant": (
                        f"高互动表现（热度 {note.latest_heat_score}，点赞 {note.latest_likes}，收藏 {note.latest_collects}）"
                        if is_zh
                        else (
                            f"High engagement (Heat {note.latest_heat_score}, "
                            f"{note.latest_likes} likes, {note.latest_collects} collects)"
                        )
                    ),
                    "sentiment": "positive",
                    "relevance_score": score,
                }
            )

        keywords_seen: list[str] = []
        for note in sorted_notes:
            for kw in note.matched_keywords_json or []:
                if kw not in keywords_seen:
                    keywords_seen.append(kw)

        if is_zh:
            return TopicSummaryOutput(
                executive_summary=(
                    f"「{topic_name}」自动化抽取简报：本期共汇总 {len(notes)} 篇去重笔记"
                    f"（平均热度分：{avg_heat}）。"
                ),
                key_insights=[
                    f"本期命中的核心关键词：{'、'.join(keywords_seen) or topic_name}。",
                    (
                        f"热度最高的笔记为「{top_notes[0].title or top_notes[0].platform_note_id}」，"
                        f"热度分达到 {top_notes[0].latest_heat_score}。"
                        if top_notes
                        else "暂无可用笔记。"
                    ),
                ],
                user_interest_highlights=highlights,
                overall_sentiment="positive" if notes else "neutral",
                recommended_actions=[
                    "点击下方高价值笔记原链接，查看完整图文与评论区反馈。",
                    "持续关注后续定时采集中热度增量（heat_delta）突增的潜力内容。",
                ],
            )

        return TopicSummaryOutput(
            executive_summary=(
                f"Automated extractive brief for '{topic_name}' covering {len(notes)} "
                f"deduplicated notes (average heat score: {avg_heat})."
            ),
            key_insights=[
                f"Matched keywords across period: {', '.join(keywords_seen) or topic_name}.",
                (
                    f"Top performing note '{top_notes[0].title or top_notes[0].platform_note_id}' "
                    f"reached heat score {top_notes[0].latest_heat_score}."
                    if top_notes
                    else "No notes available."
                ),
            ],
            user_interest_highlights=highlights,
            overall_sentiment="positive" if notes else "neutral",
            recommended_actions=[
                "Review top highlighted notes via their original links for qualitative context.",
                "Monitor heat delta across subsequent crawl runs to spot emerging breakouts.",
            ],
        )

    def _repair_output(
        self,
        raw_dict: dict[str, Any],
        notes: Sequence[Note],
    ) -> TopicSummaryOutput:
        by_platform_id = {n.platform_note_id: n for n in notes}
        by_title = {n.title.strip(): n for n in notes if n.title}

        highlights_raw = raw_dict.get("user_interest_highlights") or []
        repaired_highlights: list[dict[str, Any]] = []
        if isinstance(highlights_raw, list):
            for item in highlights_raw:
                if not isinstance(item, dict):
                    continue
                nid = str(item.get("note_id") or "").strip()
                title = str(item.get("title") or "").strip()
                matched_note = by_platform_id.get(nid) or by_title.get(title)
                note_url = str(item.get("note_url") or "").strip()
                if matched_note is not None:
                    nid = matched_note.platform_note_id
                    if not title:
                        title = matched_note.title
                    note_url = matched_note.note_url
                sentiment = str(item.get("sentiment") or "neutral").lower()
                if sentiment not in ("positive", "neutral", "negative"):
                    sentiment = "neutral"
                try:
                    rel_score = float(item.get("relevance_score", 0.8))
                except (TypeError, ValueError):
                    rel_score = 0.8
                rel_score = min(max(rel_score, 0.0), 1.0)
                repaired_highlights.append(
                    {
                        "title": title or nid or "Untitled Note",
                        "note_id": nid,
                        "note_url": note_url,
                        "why_relevant": str(item.get("why_relevant") or "Relevant to topic"),
                        "sentiment": sentiment,
                        "relevance_score": rel_score,
                    }
                )

        # Ensure at least top notes with clickable links are represented if LLM omitted highlights
        if not repaired_highlights and notes:
            for note in sorted(notes, key=lambda n: n.latest_heat_score, reverse=True)[:3]:
                repaired_highlights.append(
                    {
                        "title": note.title or note.platform_note_id,
                        "note_id": note.platform_note_id,
                        "note_url": note.note_url,
                        "why_relevant": f"Top heat score {note.latest_heat_score}",
                        "sentiment": "neutral",
                        "relevance_score": 0.75,
                    }
                )

        return TopicSummaryOutput(
            executive_summary=str(
                raw_dict.get("executive_summary") or "Summary generated."
            ).strip(),
            key_insights=[str(x).strip() for x in (raw_dict.get("key_insights") or []) if str(x).strip()],
            user_interest_highlights=repaired_highlights,
            overall_sentiment=str(raw_dict.get("overall_sentiment") or "neutral").strip(),
            recommended_actions=[
                str(x).strip()
                for x in (raw_dict.get("recommended_actions") or [])
                if str(x).strip()
            ],
        )

    def render_markdown(
        self,
        topic_name: str,
        summary: TopicSummaryOutput,
        notes: Sequence[Note],
        *,
        locale: str = "zh-CN",
    ) -> str:
        is_zh = locale != "en-US"
        if is_zh:
            lines: list[str] = [
                f"# {topic_name} — 趋势情报简报",
                "",
                "## 执行摘要",
                summary.executive_summary,
                "",
            ]
            if summary.key_insights:
                lines.append("## 关键洞察")
                for insight in summary.key_insights:
                    lines.append(f"- {insight}")
                lines.append("")

            lines.append("## 重点推荐笔记")
            if summary.user_interest_highlights:
                for item in summary.user_interest_highlights:
                    title = item.get("title") or item.get("note_id") or "笔记"
                    url = item.get("note_url") or ""
                    why = item.get("why_relevant") or ""
                    sentiment = item.get("sentiment") or "neutral"
                    score = item.get("relevance_score", 0.0)
                    link_md = f"[{title}]({url})" if url else title
                    lines.append(
                        f"- **{link_md}**（情绪：`{sentiment}`，相关度：`{score:.2f}`）：{why}"
                    )
            else:
                lines.append("- 暂无重点推荐笔记。")
            lines.append("")

            lines.append("## 收录笔记与原始链接")
            for idx, note in enumerate(notes, start=1):
                title = note.title or note.platform_note_id
                lines.append(
                    f"{idx}. [{title}]({note.note_url}) — "
                    f"热度 `{note.latest_heat_score}` "
                    f"（点赞 {note.latest_likes}，收藏 {note.latest_collects}，评论 {note.latest_comments}）"
                )
            lines.append("")
            lines.append(f"**整体情绪倾向：** `{summary.overall_sentiment}`")
            if summary.recommended_actions:
                lines.append("")
                lines.append("## 行动建议")
                for act in summary.recommended_actions:
                    lines.append(f"- {act}")

            return "\n".join(lines).strip()

        lines = [
            f"# {topic_name} — Trend Intelligence Report",
            "",
            "## Executive Summary",
            summary.executive_summary,
            "",
        ]
        if summary.key_insights:
            lines.append("## Key Insights")
            for insight in summary.key_insights:
                lines.append(f"- {insight}")
            lines.append("")

        lines.append("## User Interest Highlights")
        if summary.user_interest_highlights:
            for item in summary.user_interest_highlights:
                title = item.get("title") or item.get("note_id") or "Note"
                url = item.get("note_url") or ""
                why = item.get("why_relevant") or ""
                sentiment = item.get("sentiment") or "neutral"
                score = item.get("relevance_score", 0.0)
                link_md = f"[{title}]({url})" if url else title
                lines.append(
                    f"- **{link_md}** (sentiment: `{sentiment}`, relevance: `{score:.2f}`): {why}"
                )
        else:
            lines.append("- No highlights extracted.")
        lines.append("")

        lines.append("## Included Notes & Original Links")
        for idx, note in enumerate(notes, start=1):
            title = note.title or note.platform_note_id
            lines.append(
                f"{idx}. [{title}]({note.note_url}) — "
                f"Heat `{note.latest_heat_score}` "
                f"(Likes {note.latest_likes}, Collects {note.latest_collects}, Comments {note.latest_comments})"
            )
        lines.append("")
        lines.append(f"**Overall Sentiment:** `{summary.overall_sentiment}`")
        if summary.recommended_actions:
            lines.append("")
            lines.append("## Recommended Actions")
            for act in summary.recommended_actions:
                lines.append(f"- {act}")

        return "\n".join(lines).strip()

    async def summarize(
        self,
        topic_name: str,
        notes: Sequence[Note],
        adapter: LLMProviderAdapter | None = None,
        *,
        allow_extractive_fallback: bool = False,
        system_prompt: str | None = None,
        user_prompt_template: str | None = None,
        topic_custom_prompt: str | None = None,
        custom_prompt_override: str | None = None,
        keywords: Sequence[str] | None = None,
        period_days: int = 7,
        locale: str = "zh-CN",
    ) -> tuple[TopicSummaryOutput, str]:
        if adapter is None:
            if not allow_extractive_fallback:
                raise LLMError("No active LLM provider configured")
            summary = self.extractive_fallback_summary(topic_name, notes, locale=locale)
            return summary, self.render_markdown(topic_name, summary, notes, locale=locale)

        messages = self.build_messages(
            topic_name,
            notes,
            system_prompt=system_prompt,
            user_prompt_template=user_prompt_template,
            topic_custom_prompt=topic_custom_prompt,
            custom_prompt_override=custom_prompt_override,
            keywords=keywords,
            period_days=period_days,
        )
        try:
            raw_reply = await adapter.complete(messages, json_mode=True)
            parsed = extract_json_payload(raw_reply)
            summary = self._repair_output(parsed, notes)
            return summary, self.render_markdown(topic_name, summary, notes, locale=locale)
        except Exception as exc:
            if allow_extractive_fallback:
                summary = self.extractive_fallback_summary(topic_name, notes, locale=locale)
                return summary, self.render_markdown(topic_name, summary, notes, locale=locale)
            if isinstance(exc, LLMError):
                raise
            raise LLMError(f"Failed to parse structured LLM summary: {exc}") from exc
