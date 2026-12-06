# Product Requirements Document (PRD): XHS Radar

**Product Name:** XHS Radar (Xiaohongshu Trend Intelligence & Periodic Reporting Platform)  
**Version:** 1.0  
**Date:** 2026-12-05  
**Target Deployment:** Self-hosted Ubuntu Cloud VPS / Docker / Tailscale (simulated locally in WSL2)

---

## 1. Product Vision & Goals

**Vision:** Empower researchers, product builders, and brand analysts with an autonomous, self-hosted social intelligence platform that continuously monitors Xiaohongshu (`https://www.xiaohongshu.com`)—and future content platforms—by topic and keyword, tracks engagement velocity over time without duplicate noise, synthesizes high-signal digests using any preferred LLM provider, and delivers actionable reports with verified original note links via an enterprise Web UI and push channels.

**Core Goals:**
1. **Zero-Noise Intelligence:** Deduplicate notes across overlapping keywords and repeated scheduled runs while preserving longitudinal engagement snapshots (`likes`, `collects`, `comments`, `shares`, `heat_score`).
2. **Provider & Platform Freedom:** Never lock users into one LLM vendor or one social platform. Support OpenAI-compatible (DeepSeek, OpenAI, Moonshot, Qwen, Ollama, vLLM) and Anthropic-compatible LLMs, plus a clean `PlatformConnector` interface.
3. **Cloud-First Lightweight Operation:** Authenticate and sign Xiaohongshu requests in pure Python (`xhshow` + cookie/`curl` import) without requiring a heavy desktop Chrome GUI on a cloud VPS.
4. **Future-Ready Assistant Foundation:** Define clean, non-blocking extension abstractions (`MemoryStore`, `HyMemorySdkAdapter`, `AssistantSkill`, `AssistantOrchestrator`) modeled on `Tencent-Hunyuan/Hy-Memory` and OpenClaw-style skill orchestration.

---

## 2. Target User Personas

| Persona | Primary Needs | Key Workflows in XHS Radar |
|---|---|---|
| **Market / Trend Analyst** | Track emerging consumer discussions across 5–15 topics; spot rising notes early; share daily/weekly briefs with stakeholders. | Configure Topics & Cron Schedules -> Inspect Heat Trend Analytics -> Generate & Dispatch Periodic Reports to Feishu/Email. |
| **Product / AI Builder** | Monitor user pain points, tool reviews, and competitor launches; query past findings conversationally. | Explore Deduplicated Notes with `xsec_token` links -> Switch LLM models -> Use Assistant & Memory extensions. |
| **Self-Hosted Operator / DevOps** | Deploy securely on a small Ubuntu VPS or behind Tailscale; keep cookies/API keys private; diagnose auth/anti-bot health quickly. | Import DevTools `curl` in Auth Settings -> Verify health -> Run systemd/Nginx or Tailscale Serve. |

---

## 3. Functional Requirements (`R1`–`R5`)

### R1. Research, Development Plan & Product Specification
- Deliver `docs/research-report.md` (verified 2026-12-05 GitHub metrics, auth/signing deep dive, maintenance/license matrix, architectural recommendation), `docs/development-plan.md`, and `docs/prd.md`.

### R2. Extensible Multi-Platform Scheduled Retrieval, Multi-LLM Summarization & Periodic Reporting
1. **Platform Connector Abstraction (`PlatformConnector` + `ConnectorRegistry`):**
   - `verify_auth(credential) -> AuthHealthResult`
   - `search_notes(keyword, limit, credential) -> list[NormalizedNote]`
   - `fetch_note_detail(note_id, credential, xsec_token=None) -> NormalizedNote | None`
   - Built-in connectors:
     - `xiaohongshu` / `live_api` (`XiaohongshuConnector` using `httpx` + `xhshow` pure-Python signing + `/api/sns/web/worldcup/note/seo` fallback).
     - `xiaohongshu` / `fixture` (`MockXiaohongshuConnector` with deterministic incremental updates for testing & offline demo).
     - `rss` / `rss_stub` (`RssStubConnector` validating multi-platform extensibility without modifying core services).
2. **Credential Onboarding & Health Diagnostics:**
   - Support importing raw cookie strings, JSON header maps, or pasted Chrome DevTools `curl` commands (`curl_parser.py` strips transient signed headers such as `x-s`, `x-s-common`, `x-t`, `x-rap-param` while keeping cookies and stable browser fingerprint headers).
   - Map upstream responses deterministically: `200 + success=true` -> `valid`; `401` / `-100` -> `expired`; `406` / `461` / `471` / `300015` / `300031` -> `rate_limited`; other errors -> `error`.
   - Degrade gracefully during detail fetches: if search cards succeed and some detail calls hit `406`/`461`/timeout, persist search-card notes and mark `CrawlRun.status = "partial"`.
3. **Scheduled Retrieval & Automated Periodic Reporting (`APScheduler`):**
   - Per-topic `schedule_cron` (5-field UTC cron) or `schedule_interval_minutes` (min `5`).
   - Per-topic `report_schedule_cron` with **empty-report suppression** (skip creating a `Report` or sending notifications if zero unreported notes exist).
   - Immediate scheduler sync when topics are created, updated, or deleted, persisting `next_run_at`.
4. **Multi-LLM Summarization (`LLMProviderAdapter`):**
   - Support `openai_compat` (DeepSeek, OpenAI, Moonshot, Qwen, Ollama, vLLM) and `anthropic_compat` (Claude/compatible `/v1/messages`).
   - Support testing latency/connectivity and switching the active provider (`is_active`) via API/UI.
   - Produce validated `TopicSummaryOutput` JSON (`executive_summary`, `key_insights`, `user_interest_highlights` with clickable `note_url`, `overall_sentiment`, `recommended_actions`) + deterministic clean Markdown (`summary_markdown`).
   - Automatically fall back once without `response_format={"type": "json_object"}` if a custom OpenAI-compatible endpoint returns HTTP `400` for unsupported JSON-mode parameters.
5. **Push Notifications (`NotificationChannel`):**
   - `email_smtp`: Multipart plain-text + HTML email over SMTP TLS/STARTTLS.
   - `webhook`: `generic`, `feishu`, `dingtalk` (with optional HMAC-SHA256 timestamp signing), `wecom`, and `slack`.
   - Support `dry_run` preview testing and record per-channel dispatch logs in `reports.dispatch_log_json`.

### R3. Database Design, Deduplication & Heat Trend Analysis
- **Canonical Note Deduplication:** Enforce `UniqueConstraint("platform", "platform_note_id")` in `notes`. Repeated crawls merge `matched_keywords_json`, update mutable metadata, compute `heat_delta`, and append a `note_snapshots` row.
- **Multi-Topic Isolation (`topic_notes`):** Allow multiple topics to match the same canonical note independently without overwriting each other's topic association or `last_reported_at` watermark.
- **Duplicate-Report Prevention:** Track `report_items` and `topic_notes.last_reported_at` / `notes.last_reported_at` so scheduled and default manual reports only include previously unreported notes unless `include_already_reported=true` is explicitly requested.
- **Heat Score & Trend Analytics:** Compute deterministic recency-weighted `heat_score` and aggregate `note_snapshots` by `day` or `hour` bucket, keyword breakdown, and rising/cooling leaderboard.

### R4. Enterprise Web UI, Cloud Simulation & Security
- Responsive React + TypeScript + Tailwind CSS management console with 6 primary views (`/`, `/topics`, `/notes`, `/trends`, `/reports`, `/settings`).
- Local WSL simulation of single-process Ubuntu production (`SERVE_FRONTEND_DIST=true`), production Ubuntu `systemd` + `nginx` configs, Docker Compose, and optional Tailscale `serve` setup keeping the app bound to `127.0.0.1:8000`.
- **Zero Secret Exposure:** `docs/secret.md` must never be committed to git or copied into source/docs/logs; API responses always mask secrets (`api_key`, `cookie_str`, SMTP `password`, webhook `secret`).

### R5. Extensibility Architecture for Personal Assistant Bot & Hy-Memory
- Non-blocking extension layer (`backend/app/extensions/` and `/api/v1/extensions/*`) providing:
  - `MemoryStore` ABC + `LocalSqliteMemoryStore` (zero-dependency persistent store) + optional `HyMemorySdkAdapter` wrapping `Tencent-Hunyuan/Hy-Memory`.
  - Full scene/mode/layer taxonomy matching `Hy-Memory` 2.0: `chat` (8-layer L0–L7 hierarchy with `L7_INTENTION` expiration), `working` (`WorkingFact` + `Experiences`), `coding` (version-evolution diff chain), and `lite` / `pro` / `ultra` retrieval modes.
  - Simplified OpenClaw-style `AssistantSkill` protocol and `AssistantOrchestrator` with built-in skills (`SearchSavedNotesSkill`, `TopicTrendBriefSkill`, `TriggerTopicCrawlSkill`).

---

## 4. Non-Functional & Security Requirements

| Category | Requirement |
|---|---|
| **Security & Secret Hygiene** | `.gitignore` excludes `docs/secret.md`, `.env*` (except `.env.example`), `data/`, `*.db*`. All secret fields masked on API reads. No raw cookies or API keys in logs. |
| **Concurrency & Reliability** | SQLite WAL mode (`journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`, `synchronous=NORMAL`); single-worker process (`--workers 1`); per-topic `asyncio.Lock` for crawl serialization. |
| **Time Handling** | All timestamps stored and serialized in UTC via a `UTCDateTime` SQLAlchemy `TypeDecorator`, preventing naive-vs-aware `TypeError`. |
| **UI Responsiveness & Quality** | Zero console errors, zero uncaught page errors, zero 5xx API responses, zero horizontal overflow across desktop (`1440x900`) and mobile (`375x812`). |
| **Static SPA Routing Safety** | In production serving mode, `/api/*`, `/healthz`, `/docs`, `/openapi.json`, and `/redoc` must never be shadowed by SPA `index.html` fallback. |

---

## 5. Database Schema & Mathematical Specifications

### 5.1 Core Tables (SQLite)

1. **`topics`**: `id`, `name` (unique), `platform` (default `"xiaohongshu"`), `keywords_json`, `connector_mode` (`"live_api" | "fixture" | "rss_stub"`), `schedule_cron`, `schedule_interval_minutes` (default `360`, min `5`), `max_notes_per_run` (`1..100`), `report_schedule_cron` (default `"0 9 * * *"`), `enabled`, `last_run_at`, `next_run_at`, `created_at`, `updated_at`.
2. **`platform_credentials`**: `id`, `name`, `platform`, `auth_type` (`"cookie" | "curl" | "playwright_storage" | "api_token"`), `cookie_str`, `headers_json`, `is_active`, `status` (`"unverified" | "valid" | "expired" | "rate_limited" | "error"`), `last_verified_at`, `last_error`, `created_at`, `updated_at`.
3. **`llm_providers`**: `id`, `name` (unique), `provider_type` (`"openai_compat" | "anthropic_compat"`), `base_url`, `api_key`, `model`, `temperature` (default `0.2`), `max_tokens` (default `2048`), `is_active`, `last_tested_at`, `last_test_status`, `created_at`, `updated_at`.
4. **`notification_channels`**: `id`, `name` (unique), `channel_type` (`"email_smtp" | "webhook"`), `webhook_format` (`"generic" | "feishu" | "dingtalk" | "wecom" | "slack"`), `config_json`, `enabled`, `last_sent_at`, `last_error`, `created_at`, `updated_at`.
5. **`crawl_runs`**: `id`, `topic_id` (FK `topics.id` CASCADE), `platform`, `trigger_type` (`"manual" | "scheduled"`), `status` (`"running" | "success" | "partial" | "failed"`), `notes_fetched`, `notes_new`, `notes_updated`, `error_message`, `started_at`, `finished_at`.
6. **`notes`** (Canonical Deduplicated Store): `id`, `platform`, `platform_note_id`, `primary_topic_id` (FK `topics.id` SET NULL), `matched_keywords_json`, `title`, `content`, `note_type` (`"normal" | "video"`), `author_id`, `author_name`, `note_url`, `xsec_token`, `cover_url`, `tags_json`, `published_at`, `latest_likes`, `latest_collects`, `latest_comments`, `latest_shares`, `latest_heat_score`, `heat_delta`, `first_seen_at`, `last_seen_at`, `last_reported_at`, `raw_payload_json`.
   - Constraint: `UniqueConstraint("platform", "platform_note_id", name="uq_notes_platform_note_id")`.
   - Indexes: `(primary_topic_id, latest_heat_score DESC)`, `(last_seen_at DESC)`, `(last_reported_at)`.
6b. **`topic_notes`** (Many-to-Many Topic Scoping & Per-Topic Report Deduplication): `id`, `topic_id` (FK `topics.id` CASCADE), `note_id` (FK `notes.id` CASCADE), `matched_keywords_json`, `first_matched_at`, `last_matched_at`, `last_reported_at`.
   - Constraint: `UniqueConstraint("topic_id", "note_id", name="uq_topic_notes_topic_note")`.
   - Indexes: `(topic_id, last_reported_at)`, `(note_id)`.
7. **`note_snapshots`** (Time-Series Engagement Metrics): `id`, `note_id` (FK `notes.id` CASCADE), `crawl_run_id` (FK `crawl_runs.id` SET NULL), `keyword`, `likes`, `collects`, `comments`, `shares`, `heat_score`, `captured_at`.
   - Index: `(note_id, captured_at DESC)`.
8. **`reports`**: `id`, `topic_id` (FK `topics.id` SET NULL, nullable for cross-topic digest), `title`, `period_start`, `period_end`, `llm_provider_name`, `llm_model`, `summary_markdown`, `structured_json`, `note_count`, `dispatch_status` (`"pending" | "dispatched" | "partial_failed" | "failed"`), `dispatch_log_json`, `created_at`.
9. **`report_items`**: `id`, `report_id` (FK `reports.id` CASCADE), `note_id` (FK `notes.id` CASCADE), `rank`, `reason`.
   - Constraint: `UniqueConstraint("report_id", "note_id", name="uq_report_items_report_note")`.
10. **`assistant_memory_records`**: `id`, `user_id` (default `"default_user"`), `scene` (`"chat" | "working" | "coding"`), `layer` (default `"L2_FACT"`), `mode` (`"lite" | "pro" | "ultra"`), `content`, `metadata_json`, `expires_at`, `created_at`.

### 5.2 Heat Score & Deduplication Formulas

- **Weighted Engagement:**
  $$\text{raw\_engagement} = 1.0 \cdot \text{likes} + 2.0 \cdot \text{collects} + 3.0 \cdot \text{comments} + 4.0 \cdot \text{shares}$$
- **Recency Factor:**
  If `published_at` is present:
  $$\text{age\_hours} = \max\left(\frac{\text{ref\_time} - \text{published\_at}}{3600}, 1.0\right), \quad \text{recency\_factor} = \frac{1.0}{(1.0 + \text{age\_hours} / 72.0)^{0.35}}$$
  Otherwise $\text{recency\_factor} = 1.0$.
- **Heat Score & Delta:**
  $$\text{heat\_score} = \text{round}(\max(\text{raw\_engagement} \times \text{recency\_factor}, 0.0), 2)$$
  $$\text{heat\_delta} = \text{round}(\text{new\_heat\_score} - \text{previous\_latest\_heat\_score}, 2)$$
- **Canonical Note URL:**
  `https://www.xiaohongshu.com/explore/{note_id}` (with `?xsec_token={url_encoded_token}&xsec_source=pc_search` appended when `xsec_token` is present).

---

## 6. REST API Contracts (`/api/v1`)

All payloads use `snake_case`. Errors return `{"detail": "..."}`.

| Group | Endpoints | Key Responsibilities |
|---|---|---|
| **Health & Overview** | `GET /healthz`, `GET /api/v1/overview` | Service/DB/scheduler liveness; KPI totals, recent runs, top notes, active LLM & credential status. |
| **Topics & Runs** | `GET/POST /api/v1/topics`, `PATCH/DELETE /api/v1/topics/{id}`, `POST /api/v1/topics/{id}/run`, `GET /api/v1/runs` | Topic CRUD, immediate APScheduler sync, manual crawl trigger, run history. |
| **Credentials** | `GET/POST /api/v1/credentials`, `PATCH/DELETE /api/v1/credentials/{id}`, `POST /api/v1/credentials/{id}/verify` | `curl`/cookie normalization, masked previews, live auth probe. |
| **LLM Providers** | `GET/POST /api/v1/providers`, `PATCH/DELETE /api/v1/providers/{id}`, `POST /api/v1/providers/{id}/activate`, `POST /api/v1/providers/{id}/test` | Multi-provider config, masked `api_key`, active switching, latency test. |
| **Notification Channels** | `GET/POST /api/v1/channels`, `PATCH/DELETE /api/v1/channels/{id}`, `POST /api/v1/channels/{id}/test` | SMTP & webhook config, masked secrets, dry-run/live test. |
| **Notes** | `GET /api/v1/notes`, `GET /api/v1/notes/{id}` | Paginated deduplicated note explorer with search/topic/heat/reported filters + snapshot history. |
| **Trends** | `GET /api/v1/trends?topic_id=&days=14&bucket=day\|hour` | Time-bucketed heat series, keyword breakdown, rising notes leaderboard, summary metrics. |
| **Reports** | `GET /api/v1/reports`, `GET /api/v1/reports/{id}`, `POST /api/v1/reports/generate`, `POST /api/v1/reports/{id}/dispatch` | LLM report generation with duplicate-report guard, item links, multi-channel dispatch. |
| **Extensions** | `GET /api/v1/extensions/status`, `GET/POST /api/v1/extensions/memories`, `POST /api/v1/extensions/assistant/query` | Connector/adapter capabilities, Hy-Memory records, OpenClaw-style skill execution. |

---

## 7. Web UI UX Flows & Design System

- **Visual System:** Light enterprise palette (`#F8FAFC` background, `#FFFFFF` surface cards, `#E2E8F0` borders, `#0F172A` primary text, `#FF2442` Xiaohongshu-coral primary accent, `#10B981` emerald success, `#F59E0B` amber warning).
- **Navigation:** Persistent `240px` left sidebar on desktop (`>=1024px`) collapsing cleanly into a responsive topbar + slide-over drawer on mobile (`<1024px`).
- **6 Primary Views:**
  1. **Overview (`/`):** 4 KPI cards (Total Deduplicated Notes, Active Topics, Reports Dispatched, Avg Heat Score), active credential/LLM health banners, recent crawl runs table, top trending notes with direct Xiaohongshu links.
  2. **Topics & Schedules (`/topics`):** Topic table + slide-over/modal editor (keywords, platform/connector mode, cron or interval, report cron, enabled toggle) + one-click "Run Now" + recent run log drawer.
  3. **Note Explorer (`/notes`):** Search, topic/reported/min-heat filters, sort by heat or recency, and slide-over Note Detail drawer showing full content, clickable canonical URL, and engagement snapshot history chart.
  4. **Heat Trend Analytics (`/trends`):** Topic & time-window (`7d`/`14d`/`30d`, `day`/`hour`) controls, Recharts area/line heat & engagement series, keyword breakdown bar chart, and rising/cooling leaderboard.
  5. **Periodic Reports (`/reports`):** On-demand "Generate Report" modal (topic scope, lookback window, include-already-reported toggle, dry-run), report list + rich Markdown/structured highlights reader with clickable original note links, and "Re-Dispatch" action with channel delivery logs.
  6. **Settings & Extensions (`/settings`):** Four tabbed panels:
     - *Auth & Credentials:* Paste DevTools `curl` or cookie string, inspect masked headers, run live verification.
     - *LLM Providers:* Add/edit OpenAI-compat or Anthropic-compat models, test connectivity, activate default model.
     - *Notification Channels:* Configure SMTP Email & Webhooks (`generic`, `feishu`, `dingtalk`, `wecom`, `slack`), run dry-run payload preview.
     - *Assistant & Hy-Memory:* Inspect active connectors/skills/memory backend (`local_sqlite` vs `hy_memory_sdk`), browse/add L0–L7 memories, and test conversational `AssistantOrchestrator` queries.

---

## 8. Future Extension Design: Personal Assistant Bot & Hy-Memory (`R5`)

Inspired by **`Tencent-Hunyuan/Hy-Memory`** (Apache-2.0) and **`ZJU-REAL/Easel`** (OpenClaw 113-skill architecture):

### 8.1 Memory Architecture (`MemoryStore` & `HyMemorySdkAdapter`)
- **Three Task Scenes (`scene`):**
  1. `chat`: Dual-process (System 1 fast recall + System 2 consolidation) 8-layer hierarchy:
     - `L0_BASIC_INFO`: Stable user profile attributes.
     - `L1_RAW`: Episodic interaction logs and crawl/query events.
     - `L2_FACT`: Versioned atomic facts with topic paths (e.g., user prefers clean minimalist desk setups).
     - `L3_SUMMARY`: Condensed cross-session digests.
     - `L4_IDENTITY`: Persona/role traits.
     - `L5_KNOWLEDGE`: Accumulated domain insights from analyzed Xiaohongshu notes.
     - `L6_SCHEMA`: Graph-linked conceptual schemas consolidated during `evolve()`.
     - `L7_INTENTION`: Prospective reminders/intentions with optional `expires_at` automatic expiration.
  2. `working`: Two-layer productivity memory (`WorkingFact` + value-thresholded reusable `Experiences`).
  3. `coding`: Working memory + deterministic version-evolution diff chains isolated by `user_id` + `workspace_id` + `branch`.
- **Retrieval Modes (`mode`):** `lite` (fast keyword/vector lookup), `pro` (balanced dual-process), `ultra` (deep multi-layer graph + schema synthesis).
- **Graceful Fallback:** `HyMemorySdkAdapter` delegates to `hy_memory.HyMemoryClient` when installed and configured (`MEMORY_LLM_*`, `MEMORY_EMBEDDER_*`), and transparently falls back to `LocalSqliteMemoryStore` backed by `assistant_memory_records` when running standalone.

### 8.2 Simplified OpenClaw-Style `AssistantSkill` & `AssistantOrchestrator`
- **`AssistantSkill` Protocol:** `name`, `description`, `input_schema`, `async execute(params, context) -> dict`.
- **Built-in Skills:**
  - `SearchSavedNotesSkill`: Searches deduplicated `notes` by keyword/heat.
  - `TopicTrendBriefSkill`: Synthesizes current rising trends and top notes for a topic.
  - `TriggerTopicCrawlSkill`: Invokes a fresh retrieval run via `crawler.py` on user demand.
- **`AssistantOrchestrator` Execution Loop:**
  1. Recall relevant memories (`MemoryStore.recall`) for `(user_id, query, scene)`.
  2. Route intent to the matching `AssistantSkill` (or summarize recalled context).
  3. Execute the skill safely against existing core services.
  4. Write back new `L1_RAW` / `L2_FACT` / `working` observations (`MemoryStore.remember`) for continuous personalization.
