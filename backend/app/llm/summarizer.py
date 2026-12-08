"""Topic summarization orchestration, structured JSON extraction, and Markdown rendering."""

from __future__ import annotations

import base64
import json
import logging
import re
from collections.abc import Sequence
from datetime import UTC
from typing import Any
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.llm.base import LLMError, LLMProviderAdapter, TopicSummaryOutput
from app.models.entities import Note
from app.services.media_storage import prepare_image_for_llm, resolve_local_image_path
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
logger = logging.getLogger(__name__)

_IMAGE_OR_PAYLOAD_TOKENS = (
    "image",
    "pixel",
    "too large",
    "payload",
    "content[",
    "request entity",
    "不支持图片",
    "vision",
    "multimodal",
)


def _is_image_or_payload_400(exc: LLMError) -> bool:
    if exc.status_code not in (400, 413):
        return False
    msg_lower = str(exc).lower()
    return any(tok in msg_lower for tok in _IMAGE_OR_PAYLOAD_TOKENS)


def _fmt_local_dt(dt: Any) -> str:
    if dt is None:
        return "未知"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(_SHANGHAI_TZ).strftime("%Y-%m-%d %H:%M")


def _bigrams(text: str) -> set[str]:
    normalized = re.sub(r"[^\w\u4e00-\u9fff]+", "", (text or "").lower())
    if len(normalized) < 2:
        return {normalized} if normalized else set()
    return {normalized[i : i + 2] for i in range(len(normalized) - 1)}


def cluster_similar_notes(
    notes: Sequence[Note],
    *,
    similarity_threshold: float = 0.55,
) -> dict[str, tuple[int, bool]]:
    """Group near-duplicate deal notes by 2-gram Jaccard similarity.

    Returns ``{platform_note_id: (cluster_id, is_representative)}`` only for clusters
    with at least 2 notes.
    """
    if len(notes) < 2:
        return {}

    ordered = sorted(notes, key=lambda n: float(n.latest_heat_score or 0.0), reverse=True)
    clusters: list[tuple[set[str], list[Note]]] = []

    for note in ordered:
        text = f"{note.title or ''} {(note.content or '')[:120]}"
        grams = _bigrams(text)
        if not grams:
            continue

        matched_idx: int | None = None
        for idx, (rep_grams, _members) in enumerate(clusters):
            union_len = len(grams | rep_grams)
            if union_len == 0:
                continue
            sim = len(grams & rep_grams) / union_len
            if sim >= similarity_threshold:
                matched_idx = idx
                break

        if matched_idx is not None:
            clusters[matched_idx][1].append(note)
        else:
            clusters.append((grams, [note]))

    result: dict[str, tuple[int, bool]] = {}
    cluster_id = 0
    for _rep_grams, members in clusters:
        if len(members) < 2:
            continue
        cluster_id += 1
        for pos, member in enumerate(members):
            result[member.platform_note_id] = (cluster_id, pos == 0)
    return result


class TopicSummarizer:
    """Formats notes for LLM summarization, validates structured output, and renders Markdown."""

    def __init__(self) -> None:
        self.last_analysis_meta: dict[str, Any] = {}

    def _collect_multimodal_image_blocks(
        self,
        notes: Sequence[Note],
        *,
        max_images_per_note: int | None = None,
        max_total_images: int | None = None,
        cluster_map: dict[str, tuple[int, bool]] | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        settings = get_settings()
        per_note_cap = (
            max_images_per_note
            if max_images_per_note is not None
            else int(settings.REPORT_MAX_IMAGES_PER_NOTE)
        )
        total_cap = (
            max_total_images
            if max_total_images is not None
            else int(settings.REPORT_MAX_TOTAL_IMAGES)
        )
        max_bytes = int(settings.MAX_IMAGE_FILE_BYTES)
        max_dim = int(settings.LLM_IMAGE_MAX_DIMENSION)

        blocks: list[dict[str, Any]] = []
        images_sent = 0
        images_resized = 0
        images_dedup_skipped = 0
        total_bytes = 0
        notes_with_images = 0
        cluster_images_sent: dict[int, int] = {}

        for idx, note in enumerate(notes[:80], start=1):
            if images_sent >= total_cap:
                break
            local_entries = [
                item
                for item in (note.local_images_json or [])
                if isinstance(item, dict) and item.get("rel_path")
            ]
            if not local_entries:
                continue

            cluster_info = cluster_map.get(note.platform_note_id) if cluster_map else None
            if cluster_info is not None:
                cid, is_rep = cluster_info
                sent_in_cluster = cluster_images_sent.get(cid, 0)
                if not is_rep and sent_in_cluster >= 2:
                    images_dedup_skipped += len(local_entries[: max(per_note_cap, 1)])
                    continue

            valid_files: list[tuple[Any, str]] = []
            note_limit = max(per_note_cap, 1)
            if cluster_info is not None and not cluster_info[1]:
                remaining_for_cluster = max(2 - cluster_images_sent.get(cluster_info[0], 0), 0)
                note_limit = min(note_limit, remaining_for_cluster)
            for entry in local_entries[:note_limit]:
                path = resolve_local_image_path(str(entry["rel_path"]))
                if path is None:
                    continue
                mime = str(entry.get("mime_type") or "image/webp")
                valid_files.append((path, mime))

            if not valid_files:
                continue

            note_added = 0
            total_for_note = len(valid_files)
            for pos, (path, mime) in enumerate(valid_files, start=1):
                if images_sent >= total_cap:
                    break
                raw_bytes = path.read_bytes()
                if not raw_bytes:
                    continue
                prepared = prepare_image_for_llm(
                    raw_bytes,
                    mime,
                    max_dimension=max_dim,
                    max_bytes=max_bytes,
                )
                if prepared is None:
                    logger.warning(
                        "Skipped invalid or oversized image %s for note %s",
                        path.name,
                        note.platform_note_id,
                    )
                    continue
                final_bytes, final_mime, was_resized = prepared
                if was_resized:
                    images_resized += 1
                b64 = base64.b64encode(final_bytes).decode("ascii")
                blocks.append(
                    {
                        "type": "text",
                        "text": (
                            f"[配图归属] 第 {idx} 篇笔记 (note_id={note.platform_note_id})"
                            f"《{note.title or note.platform_note_id}》原图 {pos}/{total_for_note}："
                        ),
                    }
                )
                blocks.append(
                    {
                        "type": "image_base64",
                        "mime_type": final_mime,
                        "data": b64,
                    }
                )
                images_sent += 1
                total_bytes += len(final_bytes)
                note_added += 1
                if cluster_info is not None:
                    cid = cluster_info[0]
                    cluster_images_sent[cid] = cluster_images_sent.get(cid, 0) + 1

            if note_added > 0:
                notes_with_images += 1

        return blocks, {
            "images_sent_count": images_sent,
            "images_resized_count": images_resized,
            "images_dedup_skipped_count": images_dedup_skipped,
            "images_total_bytes": total_bytes,
            "notes_with_images_count": notes_with_images,
        }

    def format_notes_block(
        self,
        notes: Sequence[Note],
        *,
        cluster_map: dict[str, tuple[int, bool]] | None = None,
    ) -> str:
        note_lines: list[str] = []
        for idx, note in enumerate(notes[:80], start=1):
            excerpt = (note.content or "").strip().replace("\n", " ")[:400]
            tags = ", ".join(note.tags_json or [])
            pub_str = _fmt_local_dt(note.published_at)
            seen_str = _fmt_local_dt(note.first_seen_at)
            cluster_tag = ""
            if cluster_map and note.platform_note_id in cluster_map:
                cid, is_rep = cluster_map[note.platform_note_id]
                role = "代表帖" if is_rep else "相似帖"
                cluster_tag = f" [同活动聚合组 #{cid} · {role}]"
            comments_seg = ""
            raw_comments = note.top_comments_json or []
            if isinstance(raw_comments, list) and raw_comments:
                snippets: list[str] = []
                for c in raw_comments[:5]:
                    if not isinstance(c, dict):
                        continue
                    txt = str(c.get("content") or "").strip().replace("\n", " ")
                    if not txt:
                        continue
                    likes = int(c.get("likes") or 0)
                    snippets.append(f"{txt[:60]}(赞{likes})")
                if snippets:
                    comments_seg = f" | 热门评论: {'; '.join(snippets)[:240]}"
            note_lines.append(
                f"{idx}. [note_id={note.platform_note_id}]{cluster_tag} "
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
                f"{comments_seg}"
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
        include_images: bool = False,
        max_images_per_note: int | None = None,
        max_total_images: int | None = None,
    ) -> list[dict[str, Any]]:
        cluster_map = cluster_similar_notes(notes[:80])
        duplicate_clusters_count = len({cid for cid, _ in cluster_map.values()})
        notes_block = self.format_notes_block(notes, cluster_map=cluster_map)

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
        user_content: Any = user_text
        img_stats = {
            "images_sent_count": 0,
            "images_resized_count": 0,
            "images_dedup_skipped_count": 0,
            "images_total_bytes": 0,
            "notes_with_images_count": 0,
        }
        if include_images:
            img_blocks, img_stats = self._collect_multimodal_image_blocks(
                notes,
                max_images_per_note=max_images_per_note,
                max_total_images=max_total_images,
                cluster_map=cluster_map,
            )
            if img_blocks:
                user_content = [
                    {
                        "type": "text",
                        "text": (
                            user_text
                            + "\n\n【附带笔记原始配图】以下按顺序附带上述候选笔记的本地原图文件，"
                            "请仔细识别图片中的活动规则、返现门槛、截止日期、表格数据与截图路径并融入分析"
                            "（注意忽略图片中的纯引流二维码与广告水印）。"
                        ),
                    },
                    *img_blocks,
                ]

        self.last_analysis_meta = {
            "include_images_requested": include_images,
            "duplicate_clusters_count": duplicate_clusters_count,
            **img_stats,
        }

        return [
            {"role": "system", "content": sys_text},
            {"role": "user", "content": user_content},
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
                lines.append("- 本期暂无值得重点推荐的笔记。")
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
            lines.append("- No high-value highlights for this period.")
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
        include_images: bool = True,
    ) -> tuple[TopicSummaryOutput, str]:
        if adapter is None:
            if not allow_extractive_fallback:
                raise LLMError("No active LLM provider configured")
            self.last_analysis_meta = {
                "include_images_requested": include_images,
                "images_sent_count": 0,
                "images_resized_count": 0,
                "images_total_bytes": 0,
                "notes_with_images_count": 0,
                "llm_usage": None,
            }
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
            include_images=include_images,
        )
        try:
            raw_reply = await adapter.complete(messages, json_mode=True)
            parsed = extract_json_payload(raw_reply)
            summary = self._repair_output(parsed, notes)
            self.last_analysis_meta["llm_usage"] = getattr(adapter, "last_usage", None)
            self.last_analysis_meta.setdefault("degraded_text_only", False)
            return summary, self.render_markdown(topic_name, summary, notes, locale=locale)
        except LLMError as exc:
            if (
                include_images
                and int(self.last_analysis_meta.get("images_sent_count", 0)) > 0
                and _is_image_or_payload_400(exc)
            ):
                logger.warning(
                    "Multimodal LLM call rejected (%s); auto-degrading to text-only summary",
                    exc,
                )
                text_only_messages = self.build_messages(
                    topic_name,
                    notes,
                    system_prompt=system_prompt,
                    user_prompt_template=user_prompt_template,
                    topic_custom_prompt=topic_custom_prompt,
                    custom_prompt_override=custom_prompt_override,
                    keywords=keywords,
                    period_days=period_days,
                    include_images=False,
                )
                try:
                    raw_reply = await adapter.complete(text_only_messages, json_mode=True)
                    parsed = extract_json_payload(raw_reply)
                    summary = self._repair_output(parsed, notes)
                    self.last_analysis_meta["llm_usage"] = getattr(adapter, "last_usage", None)
                    self.last_analysis_meta["degraded_text_only"] = True
                    self.last_analysis_meta["degraded_reason"] = str(exc)[:300]
                    md = self.render_markdown(topic_name, summary, notes, locale=locale)
                    notice = (
                        "> **提示**：多模态原图请求触发接口限制，本次报告已自动降级为纯文本摘要模式。"
                        if locale != "en-US"
                        else "> **Note**: Multimodal image input hit a provider limit; this report automatically degraded to text-only mode."
                    )
                    return summary, f"{notice}\n\n{md}"
                except Exception as fallback_exc:
                    if allow_extractive_fallback:
                        self.last_analysis_meta = {
                            "include_images_requested": include_images,
                            "images_sent_count": 0,
                            "images_resized_count": 0,
                            "images_total_bytes": 0,
                            "notes_with_images_count": 0,
                            "llm_usage": None,
                            "degraded_text_only": False,
                        }
                        summary = self.extractive_fallback_summary(topic_name, notes, locale=locale)
                        return summary, self.render_markdown(topic_name, summary, notes, locale=locale)
                    if isinstance(fallback_exc, LLMError):
                        raise
                    raise LLMError(f"Failed to parse structured LLM summary: {fallback_exc}") from fallback_exc

            if allow_extractive_fallback:
                self.last_analysis_meta = {
                    "include_images_requested": include_images,
                    "images_sent_count": 0,
                    "images_resized_count": 0,
                    "images_total_bytes": 0,
                    "notes_with_images_count": 0,
                    "llm_usage": None,
                    "degraded_text_only": False,
                }
                summary = self.extractive_fallback_summary(topic_name, notes, locale=locale)
                return summary, self.render_markdown(topic_name, summary, notes, locale=locale)
            raise
        except Exception as exc:
            if allow_extractive_fallback:
                self.last_analysis_meta = {
                    "include_images_requested": include_images,
                    "images_sent_count": 0,
                    "images_resized_count": 0,
                    "images_total_bytes": 0,
                    "notes_with_images_count": 0,
                    "llm_usage": None,
                    "degraded_text_only": False,
                }
                summary = self.extractive_fallback_summary(topic_name, notes, locale=locale)
                return summary, self.render_markdown(topic_name, summary, notes, locale=locale)
            raise LLMError(f"Failed to parse structured LLM summary: {exc}") from exc
