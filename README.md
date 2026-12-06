# XHS Radar

**Xiaohongshu Trend Intelligence, Deduplicated Heat Analytics & Periodic Reporting Platform**

XHS Radar is a self-hosted, extensible web application built for Ubuntu cloud servers (and locally simulated in WSL2) that periodically retrieves Xiaohongshu (`https://www.xiaohongshu.com`) notes by topic/keyword, tracks engagement velocity without duplicate noise, summarizes high-signal insights with configurable LLMs, and delivers periodic reports with clickable note links via an enterprise Web UI and push notifications.

---

## Key Capabilities

- **Extensible Platform Connectors (`PlatformConnector`):**
  - **Xiaohongshu Live Connector (`xhshow`):** Pure-Python cryptographic request signing (`x-s`, `x-s-common`, `x-t`, `x-rap-param`) over `httpx.AsyncClient`—zero headless browser overhead in scheduled background runs—with `/api/sns/web/worldcup/note/seo` fallback and graceful partial degradation.
  - **DevTools `curl` & Cookie Importer:** Strips stale per-request signature headers while keeping session cookies and stable browser headers.
  - **Deterministic Fixture & Secondary Platform Stub:** Built-in `MockXiaohongshuConnector` and `RssStubConnector` verifying multi-platform extensibility.
- **Deduplication & Heat Trend Engine:**
  - Enforces `(platform, platform_note_id)` uniqueness in SQLite (WAL mode) while tracking multi-topic associations (`topic_notes`), longitudinal `note_snapshots`, `heat_delta`, and duplicate-report suppression (`report_items` + `last_reported_at`).
- **Multi-LLM Summarization & Push Notifications:**
  - Switchable OpenAI-compatible (DeepSeek, OpenAI, Moonshot, Qwen, Ollama, vLLM) and Anthropic-compatible adapters generating structured JSON insights and clean Markdown reports.
  - Multi-channel dispatch via SMTP Email and Webhooks (`generic`, `feishu`, `dingtalk`, `wecom`, `slack`) with dry-run previews.
- **Enterprise Web Management UI:**
  - Responsive React + TypeScript + Tailwind CSS console covering **Overview**, **Topics & Schedules**, **Note Explorer**, **Heat Trend Analytics**, **Periodic Reports**, and **Settings & Extensions**.
- **Personal Assistant & Hy-Memory Extension Points:**
  - Clean `MemoryStore` (`LocalSqliteMemoryStore` + optional `HyMemorySdkAdapter` for `Tencent-Hunyuan/Hy-Memory` L0–L7 / `working` / `coding` scenes) and simplified OpenClaw-style `AssistantSkill` + `AssistantOrchestrator`.

---

## Architecture Overview

```text
React + TypeScript + Tailwind Web UI (frontend/)
        │  REST / JSON (/api/v1/*)
        ▼
FastAPI + APScheduler Single-Worker Service (backend/)
  ├── Platform Connectors (Xiaohongshu / Mock / RSS Stub)
  ├── Deduplication & Heat Trend Service (SQLite WAL, 10 tables)
  ├── Multi-LLM Summarizer (OpenAI-compat / Anthropic-compat)
  ├── Push Dispatchers (Email SMTP / Feishu / DingTalk / WeCom / Slack)
  └── Extensions (Hy-Memory Adapter & OpenClaw-style Assistant Skills)
```

---

## Quickstart

> **WSL2 / Linux PATH Note:** Ensure Linux Node.js and `uv` precede Windows `/mnt/*` paths if running inside WSL2:
> ```bash
> export PATH="$HOME/.nvm/versions/node/<version>/bin:$HOME/.local/bin:$PATH"
> ```

### 1. Local Development (WSL2 / Linux)

```bash
# Backend tests
cd backend
uv sync --dev
uv run pytest -v

# Start backend (:8000) + frontend Vite dev server (:5173)
cd ..
./scripts/dev.sh
```

### 2. Local Ubuntu Production Simulation (WSL2)

Builds `frontend/dist` and runs a single-process FastAPI server serving both API endpoints and the production SPA at `http://127.0.0.1:8000`:

```bash
./scripts/simulate_ubuntu_prod.sh
```

### 3. Ubuntu Cloud Deployment (`systemd` + `nginx`)

See [`deploy/ubuntu/README.md`](deploy/ubuntu/README.md) for automated setup (`deploy/ubuntu/setup.sh`), `xhs-radar.service`, and `nginx.conf`.

### 4. Docker Compose

```bash
docker compose -f deploy/docker/docker-compose.yml up -d --build
```

### 5. Private Access via Tailscale (Optional)

Bind XHS Radar strictly to `127.0.0.1:8000` and expose HTTPS privately to your tailnet without opening public firewall ports. See [`deploy/tailscale/README.md`](deploy/tailscale/README.md) and `deploy/tailscale/setup-tailscale.sh`.

---

## Security Notice (`docs/secret.md`)

**CRITICAL:** `docs/secret.md`, `.env`, and local database files (`data/*.db`) contain private credentials (API keys, Xiaohongshu cookies, SMTP/webhook secrets).
- They are explicitly excluded in `.gitignore` and **MUST NEVER** be staged, committed, or copied into source code, tests, or documentation.
- To load local secrets into your runtime SQLite database without committing them to Git, use the local-only runtime helper (`scripts/seed_from_secret.py`) or paste credentials directly in the Web UI under **Settings**.
- API endpoints mask all secret fields (`api_key`, `cookie_str`, SMTP `password`, webhook `secret`) on read.

---

## Documentation

- **[用户使用手册（图文版） (`docs/user-manual.md`)](docs/user-manual.md)** — 简体中文操作指南，涵盖小红书鉴权、自定义 LLM 提示词、通知渠道配置、Tailscale 安全登录与完整实战实例。
- [GitHub Open-Source Research Report](docs/research-report.md) — Ecosystem comparison, auth/signing deep dive (`xhshow` vs Playwright), licensing matrix, and architectural recommendation.
- [Phased Development Plan](docs/development-plan.md) — System architecture, milestone roadmap (`M1`–`M4`), verification matrix, risk mitigation, and cloud/Tailscale rollout.
- [Product Requirements Document (PRD)](docs/prd.md) — Functional/non-functional specs (`R1`–`R5`), 10-table SQLite schema, heat-score formulas, REST API contracts, UX flows, and `Hy-Memory` / Assistant extension design.
