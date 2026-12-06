# XHS Radar

**English** | [简体中文](README.zh-CN.md)

**Xiaohongshu Trend Intelligence, Deduplicated Heat Analytics, Multimodal LLM Summarization & Periodic Reporting Platform**

XHS Radar is a self-hosted, extensible web application built for Ubuntu cloud servers (with local WSL2 production simulation and Tailscale private HTTPS access) that periodically retrieves Xiaohongshu (`https://www.xiaohongshu.com`) notes by topic/keyword, tracks engagement velocity without duplicate noise, summarizes high-signal text and image insights with configurable LLMs, and delivers periodic reports with clickable note links via a bilingual enterprise Web UI (defaulting to Simplified Chinese `zh-CN` with live `en-US` switching) and multi-channel push notifications.

![XHS Radar Overview Dashboard](docs/images/01-overview.png)

---

## Key Capabilities

- **Platform Connectors & Frictionless Authentication (`PlatformConnector`):**
  - **Xiaohongshu Live Connector (`xhshow`):** Pure-Python cryptographic request signing (`x-s`, `x-s-common`, `x-t`, `x-rap-param`) over `httpx.AsyncClient`—zero headless browser overhead during scheduled background runs—with `/api/sns/web/worldcup/note/seo` fallback and graceful partial degradation.
  - **One-Click QR Code Login & DevTools Importer:** Scan a live QR code directly in the Web UI with the Xiaohongshu mobile App (powered by a headless Playwright worker with HTTP fallback, 180s TTL, and automatic credential verification), or paste a browser `Copy as cURL` command / raw Cookie string (`curl_parser` strips transient signature headers while retaining long-lived cookies and browser fingerprints).
  - **Deterministic Fixture & Secondary Platform Stub:** Built-in `MockXiaohongshuConnector` (`fixture`) and `RssStubConnector` (`rss_stub`) verifying multi-platform extensibility.

- **Freshness Filtering, Anti-Risk-Control & Deduplicated Heat Engine:**
  - **Topic Filtering & Sorting:** Configurable per-topic search sorting (`general`, `time_descending`, `popularity_descending`), note freshness filtering (`max_note_age_days`), and report ordering (`heat` or `recent`).
  - **Anti-Risk-Control Pacing & Circuit Breaker:** Built-in presets (*Conservative Anti-Ban*, *Ultra-Slow Stealth*, *Balanced Standard*) with randomized keyword/detail delays, inter-topic cooldowns, per-run detail fetch caps, schedule jitter, skipping redundant detail fetches, and persistent rate-limit cooldown protection.
  - **Deduplication & Longitudinal Heat Analytics:** Enforces `(platform, platform_note_id)` uniqueness in SQLite (WAL mode, 15 tables) while tracking multi-topic associations (`topic_notes`), time-series `note_snapshots`, `heat_delta` velocity, and duplicate-report suppression (`report_items` + `last_reported_at`).

- **Local Note Media Cache & Multimodal LLM Reporting:**
  - **Local Media Cache & On-Demand Refresh:** Automatically downloads and validates (via magic bytes) note images to `data/media/notes/<platform>/<note_id>/`, serves them via `/api/v1/notes/{id}/images/{index}`, and supports single-note detail/image refresh (`POST /api/v1/notes/{id}/refresh`).
  - **Switchable Multi-LLM Adapters:** OpenAI-compatible (DeepSeek, OpenAI, Moonshot, Qwen, Ollama, vLLM) and Anthropic-compatible adapters with configurable per-provider timeouts (`timeout_seconds`, default 120s, up to 600s).
  - **Multimodal Vision Summarization:** Optionally attaches locally cached note images (`include_images`, bounded by `REPORT_MAX_IMAGES_PER_NOTE` and `REPORT_MAX_TOTAL_IMAGES`) so vision-capable LLMs can extract rules, tables, deadlines, and screenshots from note images.
  - **Three-Tier Prompt Management & Async Report Queue:** Versioned global prompts (`prompt_versions`) with built-in presets, per-topic custom prompts, one-off ad-hoc prompt overrides, and background report generation tasks (`report_generation_tasks`) with real-time stage progress and clickable original note links.

- **Visual Scheduling, Multi-Channel Push & Config Portability:**
  - **Dedicated Schedules Console:** Visual 5-field **Cron Builder**, interval triggers, timezone support (`Asia/Shanghai`), and unified crawl/report jobs powered by single-worker APScheduler.
  - **Multi-Channel Notifications:** Multipart plain-text + HTML SMTP Email (supporting implicit SSL port `465` and `STARTTLS`) and Webhooks (`generic`, `feishu`, `dingtalk`, `wecom`, `slack`) with dry-run previews and secret redaction.
  - **JSON Configuration Import / Export:** Export and dry-run-import portable v1 bundles (`topics`, `schedules`, `prompts`, `risk_control`, `app_settings`) plus starter template downloads—strictly excluding secrets.

- **Bilingual Enterprise Web UI (`zh-CN` / `en-US`):**
  - Responsive React 18 + TypeScript + Tailwind CSS + Recharts console with 7 views: **Overview**, **Topics**, **Schedules**, **Note Explorer** (full content, local image gallery, heat trend drawer, on-demand refresh), **Heat Trend Analytics**, **Periodic Reports**, and **Settings & Extensions**.

- **Personal Assistant & Hy-Memory Extension Points:**
  - Clean `MemoryStore` (`LocalSqliteMemoryStore` + optional `HyMemorySdkAdapter` for `Tencent-Hunyuan/Hy-Memory`) and simplified OpenClaw-style `AssistantSkill` + `AssistantOrchestrator`.

---

## Architecture Overview & Tech Stack

```text
React 18 + TypeScript + Tailwind + Recharts Web UI (frontend/, 7 views, zh-CN / en-US)
        │  REST / JSON (/api/v1/*)
        ▼
FastAPI + APScheduler Single-Worker Service (backend/)
  ├── Platform Connectors (Xiaohongshu xhshow + QR Auth / Mock / RSS Stub)
  ├── Anti-Risk-Control Pacing & Deduplication Engine (SQLite WAL, 15 tables + Local Media Cache)
  ├── Multimodal LLM Summarizer & Prompt Versioning (OpenAI-compat / Anthropic-compat)
  ├── Push Dispatchers (Email SMTP / Feishu / DingTalk / WeCom / Slack)
  ├── Config Portability (v1 JSON Export / Dry-Run Import)
  └── Extensions (Hy-Memory Adapter & OpenClaw-style Assistant Skills)
```

- **Backend:** Python 3.12+, FastAPI, SQLAlchemy 2 (Async) + `aiosqlite`, Pydantic v2, APScheduler + `croniter`, `xhshow`, `httpx`, `openai`, `segno`.
- **Frontend:** React 18, TypeScript, Vite 6, Tailwind CSS, Recharts, Lucide Icons, Playwright (E2E verification & QR login browser worker).

---

## Quickstart & Deployment

> **WSL2 / Linux PATH Note:** Ensure Linux Node.js and `uv` precede Windows `/mnt/*` paths if running inside WSL2:
> ```bash
> export PATH="$HOME/.nvm/versions/node/<version>/bin:$HOME/.local/bin:$PATH"
> ```

### 1. Local Development & Verification (WSL2 / Linux)

```bash
# Backend unit & integration tests
cd backend
uv sync --dev
uv run pytest -v

# Start backend (:8000) + frontend Vite dev server (:5173)
cd ..
./scripts/dev.sh

# Full E2E verification (backend tests + frontend build + Playwright UI check)
bash scripts/verify_e2e.sh              # or pass --skip-playwright
```

### 2. Local Ubuntu Production Simulation (WSL2 / Linux)

Builds `frontend/dist` and runs a single-process FastAPI server serving both API endpoints and the production SPA at `http://127.0.0.1:8000`:

```bash
./scripts/simulate_ubuntu_prod.sh
```

### 3. Docker Compose

```bash
docker compose -f deploy/docker/docker-compose.yml up -d --build
```

### 4. Ubuntu Cloud Deployment (`systemd` + `nginx`)

See [`deploy/ubuntu/README.md`](deploy/ubuntu/README.md) for automated setup (`deploy/ubuntu/setup.sh`), `xhs-radar.service`, and `nginx.conf`.

### 5. Private HTTPS Access via Tailscale (Recommended)

Bind XHS Radar strictly to `127.0.0.1:8000` and expose HTTPS privately to your tailnet without opening public firewall ports. See [`deploy/tailscale/README.md`](deploy/tailscale/README.md) and `deploy/tailscale/setup-tailscale.sh`.

### 6. CI/CD Auto-Deploy & Remote Updates

- **GitHub Actions (Tailscale):** [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) runs backend tests and builds the frontend SPA on push to `main`, then syncs artifacts via `rsync` over Tailscale SSH and executes `deploy/ubuntu/update.sh`.
- **Manual Remote Update:** Sync local changes directly to your server over SSH with `bash scripts/deploy_remote.sh [ssh-host-alias]`.

---

## Configuration Overview (`.env.example`)

Copy [`.env.example`](.env.example) to `.env` for local overrides. Key environment variables supported by `backend/app/config.py`:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Server bind address and port |
| `DATABASE_URL` | `sqlite+aiosqlite:///.../data/xhs_radar.db` | SQLite WAL database connection string |
| `ENABLE_SCHEDULER` | `true` | Enable in-process APScheduler (must run with `--workers 1`) |
| `SERVE_FRONTEND_DIST` | `false` (`true` in prod/sim) | Serve built `frontend/dist` SPA from FastAPI |
| `CRAWL_ENABLE_PACING` | `true` | Enable anti-risk-control crawl pacing & cooldowns |
| `LLM_TIMEOUT_SECONDS` | `120.0` | Default LLM HTTP request timeout in seconds |
| `MEDIA_DIR` | `<repo>/data/media` | Root directory for locally cached note images |
| `DOWNLOAD_NOTE_IMAGES` | `true` | Automatically download note images during crawl/refresh |
| `REPORT_MAX_IMAGES_PER_NOTE` | `6` | Max cached images attached per note in multimodal reports |
| `REPORT_MAX_TOTAL_IMAGES` | `40` | Max total images attached per multimodal report request |
| `ALLOW_EXTRACTIVE_FALLBACK` | `false` | Fall back to extractive summary when LLM fails |
| `MEMORY_*` | *(unset)* | Optional `Hy-Memory` SDK LLM & embedder endpoints |

---

## Security Notice (`docs/secret.md`)

**CRITICAL:** `docs/secret.md`, `.env`, and local database files (`data/*.db`) contain private credentials (API keys, Xiaohongshu cookies, SMTP/webhook secrets).
- They are explicitly excluded in `.gitignore` and **MUST NEVER** be staged, committed, or copied into source code, tests, or documentation.
- To load local secrets into your runtime SQLite database without committing them to Git, use the local-only runtime helper (`scripts/seed_from_secret.py`) or paste credentials directly in the Web UI under **Settings**.
- API endpoints mask all secret fields (`api_key`, `cookie_str`, SMTP `password`, webhook `secret`, webhook URL tokens) on read.

---

## Documentation

- **[简体中文 README](README.zh-CN.md)** — 中文项目总览、功能特性与部署指南。
- **[用户使用手册（图文版） (`docs/user-manual.md`)](docs/user-manual.md)** — 简体中文操作指南，涵盖小红书鉴权、自定义 LLM 提示词、通知渠道配置、Tailscale 安全登录与完整实战实例。
- [Ubuntu Cloud Server Deployment Guide](deploy/ubuntu/README.md) — `systemd`, `nginx`, HTTPS, and SQLite WAL backups.
- [Tailscale Secure Private Access Guide](deploy/tailscale/README.md) — Zero-trust HTTPS access via Tailscale Serve.
- [GitHub Open-Source Research Report](docs/research-report.md) — Ecosystem comparison, auth/signing deep dive (`xhshow` vs Playwright), licensing matrix, and architectural recommendation.
- [Phased Development Plan](docs/development-plan.md) — System architecture, milestone roadmap (`M1`–`M4`), verification matrix, risk mitigation, and cloud/Tailscale rollout.
- [Product Requirements Document (PRD)](docs/prd.md) — Functional/non-functional specs (`R1`–`R5`), SQLite schema, heat-score formulas, REST API contracts, UX flows, and `Hy-Memory` / Assistant extension design.
