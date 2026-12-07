"""Deterministic Beijing-time helpers and responsive HTML email renderer."""

from __future__ import annotations

import html
import re
import urllib.parse
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.notifications.base import NotificationPayload

BEIJING_TZ = ZoneInfo("Asia/Shanghai")

_SENTIMENT_STYLE: dict[str, tuple[str, str, str]] = {
    "positive": ("积极利好", "#ECFDF5", "#047857"),
    "mixed": ("喜忧参半", "#FFFBEB", "#B45309"),
    "neutral": ("中性客观", "#F1F5F9", "#475569"),
    "negative": ("偏谨慎/避坑", "#FFF1F2", "#BE123C"),
}

_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_BOLD_RE = re.compile(r"\*\*([^\*\n]+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^\*\n]+?)\*(?!\*)")
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$")
_ORDERED_LI_RE = re.compile(r"^\d+\.\s+(.+)$")
_WHY_SEGMENT_RE = re.compile(r"^【([^】]+)】\s*(.*)$")


def to_beijing_dt(dt: datetime | None) -> datetime:
    """Convert a naive/aware datetime to Asia/Shanghai (UTC+8)."""
    if dt is None:
        return datetime.now(BEIJING_TZ)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(BEIJING_TZ)


def format_beijing_time(
    dt: datetime | None,
    *,
    locale: str = "zh-CN",
    include_tz_label: bool = True,
) -> str:
    """Format a datetime as YYYY-MM-DD HH:MM in Beijing Time (UTC+8)."""
    local_dt = to_beijing_dt(dt)
    formatted = local_dt.strftime("%Y-%m-%d %H:%M")
    if not include_tz_label:
        return formatted
    suffix = "北京时间" if locale != "en-US" else "UTC+8"
    return f"{formatted} ({suffix})"


def _safe_http_url(url: str | None) -> str | None:
    if not url:
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    try:
        parsed = urllib.parse.urlsplit(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
        return cleaned
    return None


def _render_inline_markdown(text: str) -> str:
    """Escape HTML and convert inline code, links, bold, and italic deterministically."""
    escaped = html.escape(text, quote=True)
    code_tokens: list[str] = []

    def _stash_code(match: re.Match[str]) -> str:
        idx = len(code_tokens)
        code_tokens.append(
            '<code style="background:#F1F5F9;color:#BE123C;padding:1px 6px;'
            "border-radius:4px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;"
            f'font-size:12px;">{match.group(1)}</code>'
        )
        return f"\x00CODE{idx}\x00"

    working = _INLINE_CODE_RE.sub(_stash_code, escaped)

    def _replace_link(match: re.Match[str]) -> str:
        label = match.group(1)
        raw_url = html.unescape(match.group(2))
        safe_url = _safe_http_url(raw_url)
        if safe_url is None:
            return label
        return (
            f'<a href="{html.escape(safe_url, quote=True)}" target="_blank" '
            'rel="noopener noreferrer" '
            'style="color:#E11D48;text-decoration:none;font-weight:600;">'
            f"{label}</a>"
        )

    working = _MD_LINK_RE.sub(_replace_link, working)
    working = _BOLD_RE.sub(
        r'<strong style="color:#0F172A;font-weight:600;">\1</strong>',
        working,
    )
    working = _ITALIC_RE.sub(r"<em>\1</em>", working)

    for idx, token_html in enumerate(code_tokens):
        working = working.replace(f"\x00CODE{idx}\x00", token_html)
    return working


def markdown_to_email_html(md_text: str) -> str:
    """Convert Markdown text into email-safe inline-styled HTML."""
    lines = (md_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    paragraph_buf: list[str] = []
    list_type: str | None = None
    list_items: list[str] = []
    quote_buf: list[str] = []
    in_code_block = False
    code_buf: list[str] = []

    def _flush_paragraph() -> None:
        if not paragraph_buf:
            return
        joined = "<br>".join(_render_inline_markdown(line) for line in paragraph_buf)
        out.append(
            '<p style="margin:0 0 12px;font-size:14px;line-height:1.7;color:#334155;">'
            f"{joined}</p>"
        )
        paragraph_buf.clear()

    def _flush_list() -> None:
        nonlocal list_type
        if not list_items or list_type is None:
            list_items.clear()
            list_type = None
            return
        tag = list_type
        items_html = "".join(
            f'<li style="margin:0 0 6px;font-size:14px;line-height:1.65;color:#334155;">{item}</li>'
            for item in list_items
        )
        out.append(
            f'<{tag} style="margin:0 0 14px;padding-left:20px;">{items_html}</{tag}>'
        )
        list_items.clear()
        list_type = None

    def _flush_quote() -> None:
        if not quote_buf:
            return
        joined = "<br>".join(_render_inline_markdown(line) for line in quote_buf)
        out.append(
            '<blockquote style="margin:0 0 14px;padding:10px 14px;border-left:3px solid #FF2442;'
            'background:#FFF1F2;border-radius:0 8px 8px 0;font-size:13px;line-height:1.65;'
            f'color:#475569;">{joined}</blockquote>'
        )
        quote_buf.clear()

    def _flush_all_text() -> None:
        _flush_paragraph()
        _flush_list()
        _flush_quote()

    for raw_line in lines:
        stripped = raw_line.strip()

        if stripped.startswith("```"):
            _flush_all_text()
            if not in_code_block:
                in_code_block = True
                code_buf.clear()
            else:
                in_code_block = False
                code_html = html.escape("\n".join(code_buf))
                out.append(
                    '<pre style="margin:0 0 14px;padding:12px 14px;background:#0F172A;'
                    "color:#E2E8F0;border-radius:8px;overflow-x:auto;"
                    "font-family:ui-monospace,SFMono-Regular,Menlo,monospace;"
                    f'font-size:12px;line-height:1.55;"><code>{code_html}</code></pre>'
                )
                code_buf.clear()
            continue

        if in_code_block:
            code_buf.append(raw_line)
            continue

        if not stripped:
            _flush_all_text()
            continue

        if stripped in {"---", "***", "___"}:
            _flush_all_text()
            out.append('<hr style="border:none;border-top:1px solid #E2E8F0;margin:18px 0;">')
            continue

        heading_match = _HEADING_RE.match(stripped)
        if heading_match:
            _flush_all_text()
            level = len(heading_match.group(1))
            content = _render_inline_markdown(heading_match.group(2).strip())
            if level == 1:
                out.append(
                    '<h1 style="margin:0 0 14px;font-size:20px;line-height:1.35;'
                    f'font-weight:700;color:#0F172A;">{content}</h1>'
                )
            elif level == 2:
                out.append(
                    '<h2 style="margin:20px 0 10px;padding-bottom:6px;border-bottom:1px solid #E2E8F0;'
                    f'font-size:16px;line-height:1.4;font-weight:700;color:#0F172A;">{content}</h2>'
                )
            elif level == 3:
                out.append(
                    '<h3 style="margin:16px 0 8px;font-size:14px;line-height:1.4;'
                    f'font-weight:700;color:#1E293B;">{content}</h3>'
                )
            else:
                out.append(
                    '<h4 style="margin:14px 0 6px;font-size:13px;line-height:1.4;'
                    f'font-weight:700;color:#334155;">{content}</h4>'
                )
            continue

        if stripped.startswith(">"):
            _flush_paragraph()
            _flush_list()
            quote_buf.append(stripped[1:].lstrip())
            continue

        if stripped.startswith(("- ", "* ")):
            _flush_paragraph()
            _flush_quote()
            if list_type != "ul":
                _flush_list()
                list_type = "ul"
            list_items.append(_render_inline_markdown(stripped[2:].strip()))
            continue

        ordered_match = _ORDERED_LI_RE.match(stripped)
        if ordered_match:
            _flush_paragraph()
            _flush_quote()
            if list_type != "ol":
                _flush_list()
                list_type = "ol"
            list_items.append(_render_inline_markdown(ordered_match.group(1).strip()))
            continue

        _flush_list()
        _flush_quote()
        paragraph_buf.append(stripped)

    if in_code_block and code_buf:
        code_html = html.escape("\n".join(code_buf))
        out.append(
            '<pre style="margin:0 0 14px;padding:12px 14px;background:#0F172A;color:#E2E8F0;'
            "border-radius:8px;overflow-x:auto;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;"
            f'font-size:12px;line-height:1.55;"><code>{code_html}</code></pre>'
        )
    _flush_all_text()
    return "\n".join(out)


def _render_why_relevant_html(why: str) -> str:
    text = (why or "").strip()
    if not text:
        return ""
    if "｜" in text or " | " in text:
        parts = [p.strip() for p in re.split(r"\s*[｜|]\s*", text) if p.strip()]
        if parts and any(_WHY_SEGMENT_RE.match(p) for p in parts):
            rows: list[str] = []
            for part in parts:
                m = _WHY_SEGMENT_RE.match(part)
                if m:
                    tag = html.escape(m.group(1))
                    detail = _render_inline_markdown(m.group(2).strip())
                    rows.append(
                        '<div style="margin:0 0 6px;font-size:13px;line-height:1.6;color:#334155;">'
                        '<span style="display:inline-block;background:#FFF1F2;color:#BE123C;'
                        'border:1px solid #FECDD3;border-radius:4px;padding:0 6px;font-size:11px;'
                        f'font-weight:700;margin-right:6px;">{tag}</span>{detail}</div>'
                    )
                else:
                    rows.append(
                        '<div style="margin:0 0 6px;font-size:13px;line-height:1.6;color:#334155;">'
                        f"{_render_inline_markdown(part)}</div>"
                    )
            return "".join(rows)
    return (
        '<p style="margin:0;font-size:13px;line-height:1.65;color:#334155;">'
        f"{_render_inline_markdown(text)}</p>"
    )


def _sentiment_badge(sentiment: str) -> str:
    key = (sentiment or "neutral").strip().lower()
    label, bg, fg = _SENTIMENT_STYLE.get(key, _SENTIMENT_STYLE["neutral"])
    return (
        f'<span style="display:inline-block;background:{bg};color:{fg};'
        'border-radius:999px;padding:2px 9px;font-size:11px;font-weight:600;">'
        f"{html.escape(label)}</span>"
    )


def _render_structured_sections(structured: dict[str, Any]) -> str:
    sections: list[str] = []

    exec_summary = str(structured.get("executive_summary") or "").strip()
    if exec_summary:
        sections.append(
            '<div style="margin:0 0 22px;padding:14px 16px;background:#FFF1F2;'
            'border-left:4px solid #FF2442;border-radius:0 10px 10px 0;">'
            '<div style="margin:0 0 6px;font-size:11px;font-weight:700;letter-spacing:0.06em;'
            'text-transform:uppercase;color:#BE123C;">执行摘要</div>'
            '<p style="margin:0;font-size:14px;line-height:1.7;color:#1E293B;">'
            f"{_render_inline_markdown(exec_summary)}</p></div>"
        )

    raw_insights = structured.get("key_insights")
    insights = [str(x).strip() for x in raw_insights if str(x).strip()] if isinstance(raw_insights, list) else []
    if insights:
        insight_rows = []
        for idx, insight in enumerate(insights, start=1):
            insight_rows.append(
                '<tr><td style="padding:0 0 8px;vertical-align:top;">'
                '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
                'style="border-collapse:collapse;background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;">'
                '<tr><td style="padding:10px 12px;width:24px;vertical-align:top;">'
                '<span style="display:inline-block;width:20px;height:20px;line-height:20px;text-align:center;'
                'border-radius:999px;background:#FFFFFF;border:1px solid #E2E8F0;font-size:11px;'
                f'font-weight:700;color:#475569;">{idx}</span></td>'
                '<td style="padding:10px 12px 10px 0;font-size:13px;line-height:1.6;color:#334155;">'
                f"{_render_inline_markdown(insight)}</td></tr></table></td></tr>"
            )
        sections.append(
            '<div style="margin:0 0 22px;">'
            '<div style="margin:0 0 10px;font-size:12px;font-weight:700;letter-spacing:0.05em;'
            'text-transform:uppercase;color:#64748B;">关键洞察</div>'
            '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
            f'style="border-collapse:collapse;">{"".join(insight_rows)}</table></div>'
        )

    raw_highlights = structured.get("user_interest_highlights")
    highlights = (
        [item for item in raw_highlights if isinstance(item, dict)]
        if isinstance(raw_highlights, list)
        else []
    )
    sections.append(
        '<div style="margin:0 0 10px;font-size:12px;font-weight:700;letter-spacing:0.05em;'
        f'text-transform:uppercase;color:#64748B;">重点推荐笔记 ({len(highlights)})</div>'
    )
    if highlights:
        cards: list[str] = []
        for idx, item in enumerate(highlights, start=1):
            title = str(item.get("title") or item.get("note_id") or f"笔记 #{idx}").strip()
            safe_url = _safe_http_url(str(item.get("note_url") or ""))
            why = str(item.get("why_relevant") or "").strip()
            sentiment = str(item.get("sentiment") or "neutral")
            try:
                score_pct = round(min(max(float(item.get("relevance_score", 0.0)), 0.0), 1.0) * 100)
            except (TypeError, ValueError):
                score_pct = None

            if safe_url:
                title_html = (
                    f'<a href="{html.escape(safe_url, quote=True)}" target="_blank" '
                    'rel="noopener noreferrer" '
                    'style="color:#0F172A;text-decoration:none;font-size:15px;font-weight:700;line-height:1.45;">'
                    f"{html.escape(title)}</a>"
                )
                footer_link = (
                    '<div style="margin-top:10px;padding-top:8px;border-top:1px dashed #E2E8F0;">'
                    f'<a href="{html.escape(safe_url, quote=True)}" target="_blank" '
                    'rel="noopener noreferrer" '
                    'style="font-size:12px;font-weight:600;color:#FF2442;text-decoration:none;">'
                    "查看小红书原文 →</a></div>"
                )
            else:
                title_html = (
                    '<span style="color:#0F172A;font-size:15px;font-weight:700;line-height:1.45;">'
                    f"{html.escape(title)}</span>"
                )
                footer_link = ""

            score_badge = (
                '<span style="display:inline-block;background:#F1F5F9;color:#475569;'
                'border-radius:999px;padding:2px 8px;font-size:11px;font-weight:600;margin-left:6px;">'
                f"匹配度 {score_pct}%</span>"
                if score_pct is not None
                else ""
            )

            cards.append(
                '<div style="margin:0 0 12px;padding:14px 16px;background:#FFFFFF;'
                'border:1px solid #E2E8F0;border-radius:10px;">'
                '<div style="margin:0 0 8px;">'
                '<span style="display:inline-block;background:#0F172A;color:#FFFFFF;'
                'border-radius:6px;padding:1px 7px;font-size:11px;font-weight:700;margin-right:8px;">'
                f"#{idx}</span>{title_html}</div>"
                f'<div style="margin:0 0 10px;">{_sentiment_badge(sentiment)}{score_badge}</div>'
                f"{_render_why_relevant_html(why)}"
                f"{footer_link}"
                "</div>"
            )
        sections.append(f'<div style="margin:0 0 22px;">{"".join(cards)}</div>')
    else:
        sections.append(
            '<div style="margin:0 0 22px;padding:14px 16px;background:#F8FAFC;'
            'border:1px dashed #CBD5E1;border-radius:10px;font-size:13px;color:#64748B;">'
            "本期筛选后暂无值得重点推荐的笔记。"
            "</div>"
        )

    raw_actions = structured.get("recommended_actions")
    actions = [str(x).strip() for x in raw_actions if str(x).strip()] if isinstance(raw_actions, list) else []
    if actions:
        action_items = "".join(
            f'<li style="margin:0 0 6px;font-size:13px;line-height:1.65;color:#1E293B;">'
            f"{_render_inline_markdown(act)}</li>"
            for act in actions
        )
        sections.append(
            '<div style="margin:0 0 8px;padding:14px 16px;background:#ECFDF5;'
            'border:1px solid #A7F3D0;border-radius:10px;">'
            '<div style="margin:0 0 8px;font-size:12px;font-weight:700;letter-spacing:0.05em;'
            'text-transform:uppercase;color:#047857;">行动建议</div>'
            f'<ul style="margin:0;padding-left:18px;">{action_items}</ul></div>'
        )

    return "\n".join(sections)


def render_report_email_html(payload: NotificationPayload) -> str:
    """Render a NotificationPayload into a styled responsive HTML email."""
    structured = dict(payload.structured_json or {})
    is_structured_report = bool(str(structured.get("executive_summary") or "").strip()) and (
        "user_interest_highlights" in structured or "overall_sentiment" in structured
    )

    beijing_time_str = format_beijing_time(payload.created_at, locale="zh-CN")
    meta_badges: list[str] = []
    if is_structured_report:
        overall_sentiment = str(structured.get("overall_sentiment") or "neutral")
        meta_badges.append(_sentiment_badge(overall_sentiment))
        raw_highlights = structured.get("user_interest_highlights")
        hl_count = len(raw_highlights) if isinstance(raw_highlights, list) else 0
        hl_label = f"重点推荐 {hl_count} 篇" if hl_count > 0 else "本期无重点推荐"
        meta_badges.append(
            '<span style="display:inline-block;background:#FFF1F2;color:#BE123C;'
            'border-radius:999px;padding:2px 9px;font-size:11px;font-weight:600;margin-left:6px;">'
            f"{hl_label}</span>"
        )
        body_html = _render_structured_sections(structured)
    else:
        body_html = markdown_to_email_html(payload.summary_markdown)

    badges_row = f'<div style="margin-top:10px;">{"".join(meta_badges)}</div>' if meta_badges else ""

    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1.0">'
        f"<title>{html.escape(payload.title)}</title></head>"
        '<body style="margin:0;padding:0;background-color:#F1F5F9;'
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;"
        'color:#0F172A;">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
        'style="background-color:#F1F5F9;padding:24px 12px;">'
        '<tr><td align="center">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
        'style="max-width:640px;background-color:#FFFFFF;border-radius:14px;'
        'overflow:hidden;border:1px solid #E2E8F0;box-shadow:0 4px 16px rgba(15,23,42,0.06);">'
        '<tr><td style="height:4px;background-color:#FF2442;font-size:0;line-height:0;">&nbsp;</td></tr>'
        '<tr><td style="padding:24px 24px 18px;border-bottom:1px solid #F1F5F9;">'
        '<div style="font-size:11px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;'
        'color:#FF2442;">XHS RADAR · 周期情报简报</div>'
        '<h1 style="margin:8px 0 6px;font-size:20px;line-height:1.35;font-weight:700;color:#0F172A;">'
        f"{html.escape(payload.title)}</h1>"
        '<div style="font-size:12px;color:#64748B;">生成时间：'
        f"{html.escape(beijing_time_str)}</div>"
        f"{badges_row}"
        "</td></tr>"
        f'<tr><td style="padding:22px 24px;">{body_html}</td></tr>'
        '<tr><td style="padding:14px 24px;background-color:#F8FAFC;border-top:1px solid #E2E8F0;'
        'font-size:11px;color:#94A3B8;text-align:center;">'
        "由 XHS Radar 自动推送 · 时间均按北京时间（UTC+8）展示"
        "</td></tr>"
        "</table></td></tr></table></body></html>"
    )
