# Development Plan: XHS Radar

**Document Version:** 1.0  
**Date:** 2026-12-05  
**Target Environment:** WSL2 Ubuntu (Local Development & Production Simulation) -> Ubuntu 22.04/24.04 LTS Cloud VPS (with optional Tailscale / Docker)

---

## 1. System Architecture Overview

XHS Radar is structured as a modular, single-deployable web application consisting of a Python FastAPI backend (`backend/`) and a React + TypeScript + Tailwind CSS SPA (`frontend/`). In development, Vite proxies `/api` and `/healthz` to FastAPI; in Ubuntu cloud production (and WSL production simulation), FastAPI serves the built `frontend/dist` bundle directly or sits behind Nginx / Tailscale Serve.

```text
+-------------------------------------------------------------------+
|                     Enterprise Web UI (React + TS)                |
|  Overview | Topics & Schedules | Notes | Trends | Reports | Admin |
+---------------------------------+---------------------------------+
                                  | REST / JSON (snake_case)
                                  v
+-------------------------------------------------------------------+
|                     FastAPI Application (:8000)                   |
|  APScheduler (AsyncIOScheduler, single worker, per-topic lock)    |
+-------+------------------+-------------------+--------------------+
        |                  |                   |
        v                  v                   v
+---------------+  +---------------+   +--------------------+
| Platform      |  | Multi-LLM     |   | Notification       |
| Connectors    |  | Adapters      |   | Channels           |
| - XHS (xhshow)|  | - OpenAI Comp.|   | - Email (SMTP)     |
| - Mock XHS    |  | - Anthropic   |   | - Webhook (Generic,|
| - RSS Stub    |  | - Extractive  |   |   Feishu/DingTalk/ |
+-------+-------+  +-------+-------+   |   WeCom/Slack)     |
        |                  |           +---------+----------+
        v                  v                     |
+------------------------------------------------+------------------+
|         SQLite (WAL Mode, UTCDateTime, 10 Core Tables)            |
|  topics | topic_notes | notes | note_snapshots | reports | ...    |
+-------------------------------------------------------------------+
        |
        v (Non-blocking Extension Layer)
+-------------------------------------------------------------------+
|  Assistant & Memory Extensions (OpenClaw Skills + Hy-Memory)      |
|  LocalSqliteMemoryStore | HyMemorySdkAdapter | AssistantOrch.     |
+-------------------------------------------------------------------+
```

### Key Architectural Invariants
1. **Strict Secret Isolation:** `docs/secret.md` and runtime `.env` / `data/*.db` files are excluded from Git via `.gitignore`. API responses mask `api_key`, `cookie_str`, SMTP `password`, and webhook `secret`.
2. **Single-Worker Scheduler Safety:** `uvicorn`, `systemd`, and Docker run `--workers 1` with `APScheduler` `AsyncIOScheduler` in FastAPI `lifespan`, preventing duplicate scheduled executions. Per-topic `asyncio.Lock` prevents overlapping manual and scheduled crawls.
3. **Platform Decoupling:** Core scheduling, deduplication, trend calculation, LLM summarization, and push notification services depend only on `PlatformConnector` and `NormalizedNote`, enabling seamless addition of new content platforms.

---

## 2. Phased Milestone Breakdown

### Milestone M1: Research, Planning, PRD & Git Hygiene
- **Deliverables:**
  - `.gitignore` (created **before** `git init`) protecting `docs/secret.md`, `.env*`, `data/`, `*.db*`, virtualenvs, and build artifacts.
  - `docs/research-report.md`: Verified GitHub ecosystem analysis and authentication/signing architecture.
  - `docs/development-plan.md`: This phased engineering blueprint.
  - `docs/prd.md`: Enterprise PRD covering functional/non-functional requirements, 10-table DB schema, API contracts, UX flows, and R5 assistant/Hy-Memory extension specs.
  - `README.md`: Project overview, quickstart, cloud/Tailscale summary, and security notice.
- **Exit Criteria:** `git check-ignore -v docs/secret.md` succeeds; `docs/secret.md` never appears in `git status` or any repository file.

### Milestone M2: Backend Core, Connectors, Deduplication, Multi-LLM, Notifications & Extensions
- **Deliverables (`backend/`):**
  - **Engine & Persistence (`db.py`, `models/entities.py`, `models/schemas.py`):** Async SQLAlchemy + `aiosqlite` with WAL mode (`journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`), `UTCDateTime` TypeDecorator, and all 10 tables.
  - **Connectors (`connectors/`):** `PlatformConnector` ABC, `ConnectorRegistry`, `XiaohongshuConnector` (`httpx` + `xhshow` pure-Python signing + `/worldcup/note/seo` fallback + graceful partial degradation), `MockXiaohongshuConnector` (deterministic fixture data with run-over-run engagement increments), `RssStubConnector`, and `curl_parser.py`.
  - **Core Services (`services/`):**
    - `dedup.py`: Canonical `(platform, platform_note_id)` upsert + `topic_notes` scoping + `note_snapshots` time-series + `heat_delta`.
    - `trends.py`: Weighted recency-adjusted `heat_score` calculation, time-bucket (`hour`/`day`) aggregation, keyword breakdown, and rising/cooling leaderboard.
    - `crawler.py`: Per-topic locked crawl orchestration recording `CrawlRun` telemetry.
    - `reporting.py`: Candidate selection avoiding duplicate reporting via `topic_notes.last_reported_at` / `notes.last_reported_at` / `report_items`, LLM invocation, and multi-channel dispatch.
    - `scheduler.py`: `APScheduler` job synchronization (`crawl_topic_{id}`, `report_topic_{id}`), next-run persistence, and empty-report suppression.
  - **Multi-LLM (`llm/`):** `OpenAICompatibleAdapter` (DeepSeek/OpenAI/Qwen/Ollama/vLLM with JSON-mode 400 fallback & bounded retry), `AnthropicCompatibleAdapter`, and `TopicSummarizer` with structured JSON repair and deterministic Markdown rendering.
  - **Notifications (`notifications/`):** `EmailSmtpChannel` and `WebhookChannel` (`generic`, `feishu`, `dingtalk`, `wecom`, `slack`).
  - **Extensions (`extensions/`):** `MemoryStore` ABC, `LocalSqliteMemoryStore` (L0–L7 + `working`/`coding` scenes + `L7_INTENTION` expiry), `HyMemorySdkAdapter`, `AssistantSkill` protocol + 3 built-in skills, and `AssistantOrchestrator`.
  - **API (`api/v1/`):** Full REST surface (`/healthz`, `/api/v1/overview`, `topics`, `runs`, `credentials`, `providers`, `channels`, `notes`, `trends`, `reports`, `extensions`).
- **Exit Criteria:** `uv run pytest -v` passes 100% across all unit and integration suites.

### Milestone M3: Enterprise Web Management UI & Headless Browser Verification
- **Deliverables (`frontend/`):**
  - React 18 + TypeScript + Vite + Tailwind CSS + `recharts` + `lucide-react`.
  - Light enterprise design system (`#F8FAFC` canvas, `#FFFFFF` cards, `#E2E8F0` borders, `#FF2442` accent), responsive 240px sidebar -> mobile drawer.
  - 6 full views: `OverviewPage` (`/`), `TopicsPage` (`/topics`), `NotesPage` (`/notes`), `TrendsPage` (`/trends`), `ReportsPage` (`/reports`), `SettingsPage` (`/settings` with 4 tabs).
  - `frontend/tests/e2e_verify.mjs`: Headless Chromium Playwright script validating desktop (`1440x900`) and mobile (`375x812`) viewports across all 6 routes.
- **Exit Criteria:** `npm run build` succeeds cleanly; Playwright E2E verifies zero console errors, zero uncaught page errors, zero 5xx responses, and zero horizontal overflow.

### Milestone M4: WSL Production Simulation, Ubuntu Cloud/Tailscale Deployment & Live Verification
- **Deliverables (`scripts/`, `deploy/`, `.env.example`):**
  - `scripts/dev.sh`, `scripts/simulate_ubuntu_prod.sh`, `scripts/seed_from_secret.py` (runtime-only seeder), `scripts/verify_e2e.sh`.
  - `deploy/ubuntu/` (`setup.sh`, `xhs-radar.service`, `nginx.conf`, `README.md`).
  - `deploy/tailscale/` (`setup-tailscale.sh`, `README.md`).
  - `deploy/docker/` (`Dockerfile`, `docker-compose.yml`).
- **Exit Criteria:** Full WSL production simulation passes; live verification against `docs/secret.md` confirms DeepSeek LLM health, Xiaohongshu auth/retrieval diagnostics, report generation, and local webhook dispatch while keeping git 100% free of secrets.

---

## 3. Database & Deduplication Strategy

1. **Canonical Note Deduplication:**
   - `notes` enforces `UniqueConstraint("platform", "platform_note_id")`.
   - Repeated crawls for the same or overlapping keywords update `matched_keywords_json`, mutable fields (`title`, `content`, `xsec_token`, `cover_url`), compute `heat_delta = new_heat_score - prev_heat_score`, and append a new `note_snapshots` row without creating duplicate `notes` rows.
2. **Multi-Topic Scoping (`topic_notes`):**
   - If Topic A ("AI Productivity") and Topic B ("Agent Workflows") both discover note `N1`, `notes` holds one canonical record and unified engagement timeline, while `topic_notes` records independent `(topic_id, note_id)` associations and per-topic `last_reported_at` timestamps.
3. **Duplicate-Report Prevention (`report_items` + `last_reported_at`):**
   - Scheduled and default manual report runs select only notes with `last_reported_at IS NULL` in the target scope, preventing repeated alerts for unchanged notes while allowing explicit `include_already_reported=true` overrides in the UI/API.

---

## 4. Verification Matrix

| Verification Layer | Scope | Tooling / Runner | Pass Criteria |
|---|---|---|---|
| **Git & Secret Audit** | `.gitignore`, working tree, git history | `git check-ignore`, `git log`, substring scan | `docs/secret.md` ignored; zero secret strings in repo or commits. |
| **Backend Unit & Integration** | `xhshow` signing, `curl` parser, dedup, heat trends, Multi-LLM, SMTP/webhook mocks, Hy-Memory adapter, API E2E | `uv run pytest -v` | 100% test pass rate with deterministic fixtures & local mock servers. |
| **Frontend Build** | TypeScript compilation & Vite bundling | `npm run build` | Zero TS or bundler errors. |
| **Headless Browser E2E** | All 6 routes on Desktop (`1440x900`) & Mobile (`375x812`) | `node frontend/tests/e2e_verify.mjs` (Playwright Chromium) | Zero console errors, zero uncaught page errors, zero 5xx responses, zero horizontal overflow. |
| **WSL Cloud Simulation** | Single-process FastAPI serving `frontend/dist` + `/healthz` + `/api/v1/*` | `scripts/simulate_ubuntu_prod.sh` | Clean startup, `/healthz` 200 OK, SPA client-route fallback works, API routes never shadowed. |
| **Live End-to-End** | Real DeepSeek LLM + Real XHS `edith.xiaohongshu.com` + Report + Local Webhook | `scripts/seed_from_secret.py` + `scripts/verify_e2e.sh --live` | Live DeepSeek completion succeeds; XHS connector executes signed requests & reports accurate status/notes; report & webhook dispatch succeed. |

---

## 5. Risk Mitigation Matrix

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| **Xiaohongshu anti-bot / captcha (`406`, `461`, `300015`) or expired cookies (`401`, `-100`)** | Medium–High | Medium | Deterministic `AuthHealthResult` diagnostics; graceful degradation retaining search-card notes (`CrawlRun.status = "partial"`); easy `curl`/cookie re-import UI; conservative pacing. |
| **SQLite `database is locked` under concurrent scheduled/manual triggers** | Medium | High | `WAL` mode + `busy_timeout=5000` + `--workers 1` + per-topic `asyncio.Lock` in `crawler.py`. |
| **Naive vs. timezone-aware `DateTime` errors in SQLite** | High (without guard) | Medium | Custom `UTCDateTime(TypeDecorator)` normalizing all reads/writes to `timezone.utc`. |
| **LLM endpoint rejecting `response_format={"type": "json_object"}`** | Medium | Medium | `OpenAICompatibleAdapter` retries once without `response_format` on `400` and parses fenced JSON cleanly. |
| **Accidental commit of `docs/secret.md` or DB files** | Low (with guard) | Critical | `.gitignore` written before `git init`; pre-commit verification; runtime seeding via `seed_from_secret.py`. |

---

## 6. Cloud Server & Tailscale Rollout Plan

1. **Standard Ubuntu VPS (`deploy/ubuntu/`):**
   - `setup.sh` installs Python `3.12` / `uv`, Node.js `22`, builds `frontend/dist`, creates a dedicated `xhsradar` system user, installs `xhs-radar.service` (bound to `127.0.0.1:8000`, `--workers 1`), and configures `nginx.conf` reverse proxy (TLS via Certbot/Let's Encrypt).
2. **Private Tailscale Access (`deploy/tailscale/`):**
   - For operators who prefer zero public internet exposure, keep Uvicorn bound strictly to `127.0.0.1:8000` and expose HTTPS privately inside the tailnet via `tailscale serve --bg 8000`.
3. **Containerized Deployment (`deploy/docker/`):**
   - Multi-stage `Dockerfile` (Node builder for `frontend/dist` + Python `uv` runtime) + `docker-compose.yml` mounting `./data:/app/data` for persistent SQLite storage.
