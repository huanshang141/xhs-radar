# XHS Radar

[English](README.md) | **简体中文**

**小红书趋势情报采集、去重热度分析、多模态 LLM 摘要与周期报告平台**

XHS Radar 是一款专为 Ubuntu 云服务器自托管部署（支持 WSL2 本地生产模拟与 Tailscale 私有 HTTPS 访问）打造的可扩展情报平台。系统按主题与关键词定时采集小红书（`https://www.xiaohongshu.com`）笔记，在严格去重的前提下追踪互动热度趋势，结合多模态大语言模型（LLM）提炼图文核心洞察，并通过默认 **简体中文（`zh-CN`）** 的双语企业级管理台（支持实时切换英文 `en-US`）与多渠道推送送达带有原笔记直达链接的周期报告。

![XHS Radar 系统总览仪表盘](docs/images/01-overview.png)

---

## 核心功能

- **平台连接器与无感鉴权（`PlatformConnector`）：**
  - **小红书实时连接器（`xhshow`）：** 基于纯 Python 密码学请求签名（`x-s`、`x-s-common`、`x-t`、`x-rap-param`）与 `httpx.AsyncClient` 实现，后台定时采集零无头浏览器开销，并支持 `/api/sns/web/worldcup/note/seo` 兜底与优雅降级。
  - **一键扫码登录与 DevTools 导入：** 支持在 Web 管理台直接生成小红书实时二维码（由无头 Playwright Worker 驱动并带 HTTP 兜底，180 秒有效期，手机小红书 App 扫码确认后自动校验保存），也支持粘贴浏览器 `Copy as cURL` 命令或原始 Cookie 字符串（`curl_parser` 自动剔除易过期的瞬态签名头，保留长效 Cookie 与浏览器指纹）。
  - **确定性测试桩与多平台扩展：** 内置 `MockXiaohongshuConnector`（`fixture`）与 `RssStubConnector`（`rss_stub`），验证多平台连接器架构的可扩展性。

- **时效过滤、防风控节奏控制与去重热度引擎：**
  - **主题筛选与排序：** 支持按主题配置搜索排序方式（`general` 综合、`time_descending` 最新、`popularity_descending` 最热）、笔记发布时效过滤（`max_note_age_days`）以及报告排序维度（`heat` 热度 / `recent` 最新）。
  - **防风控节奏与熔断保护：** 内置 *保守防风控（推荐）*、*超慢隐蔽模式*、*均衡标准模式* 等预设，支持随机化关键词与详情请求间隔、跨主题冷却、单次详情抓取上限、定时任务随机抖动、跳过重复详情抓取，以及持久化限流冷却熔断机制。
  - **严格去重与纵向热度分析：** 在 SQLite（WAL 模式，15 张表）中强制执行 `(platform, platform_note_id)` 唯一约束，同时维护多主题关联（`topic_notes`）、时间序列快照（`note_snapshots`）、热度增量（`heat_delta`）以及防重复报告机制（`report_items` + `last_reported_at`）。

- **本地笔记图片缓存与多模态 LLM 报告：**
  - **本地配图缓存与单篇刷新：** 自动下载并校验（基于文件魔数）笔记原图至 `data/media/notes/<platform>/<note_id>/`，通过 `/api/v1/notes/{id}/images/{index}` 提供服务，并支持按需刷新单篇笔记详情与配图（`POST /api/v1/notes/{id}/refresh`）。
  - **可切换多 LLM 适配器：** 支持 OpenAI 兼容接口（DeepSeek、OpenAI、Moonshot、通义千问 Qwen、Ollama、vLLM）与 Anthropic 兼容接口，支持按供应商独立配置超时时间（`timeout_seconds`，默认 120 秒，最高 600 秒）。
  - **多模态视觉摘要：** 支持在生成报告时附带本地缓存的笔记原图（`include_images`，受 `REPORT_MAX_IMAGES_PER_NOTE` 与 `REPORT_MAX_TOTAL_IMAGES` 上限控制），让视觉大模型直接提取图片中的活动规则、表格数据、截止日期与截图细节。
  - **三层提示词管理与异步报告队列：** 支持全局提示词版本管理（`prompt_versions`）与内置预设、主题专属提示词、单次生成临时指令覆盖，以及带实时阶段进度的后台异步报告队列（`report_generation_tasks`），输出附带可点击原笔记链接的 Markdown 报告。

- **可视化定时调度、多渠道推送与配置导入导出：**
  - **独立调度控制台：** 提供可视化 5 段式 **Cron 构建器**、固定间隔触发、时区支持（`Asia/Shanghai`），由单 Worker APScheduler 统一驱动采集与报告任务。
  - **多渠道消息推送：** 支持 SMTP 邮件（纯文本 + HTML 多部分正文，支持 465 隐式 SSL 与 STARTTLS）及 Webhook（`generic`、`feishu` 飞书、`dingtalk` 钉钉、`wecom` 企微、`slack`），提供 Dry-Run 预览与敏感信息脱敏。
  - **JSON 配置导入 / 导出：** 支持导出与 Dry-Run 预检导入可移植的 v1 配置包（`topics`、`schedules`、`prompts`、`risk_control`、`app_settings`）及下载空白模板——严格排除任何密钥凭据。

- **双语企业级 Web 管理台（`zh-CN` / `en-US`）：**
  - 基于 React 18 + TypeScript + Tailwind CSS + Recharts 构建，包含 7 个核心视图：**系统总览**、**主题配置**、**定时调度**、**笔记浏览**（完整正文、本地配图画廊、热度快照抽屉、单篇刷新）、**热度趋势**、**周期报告** 与 **设置与扩展**。

- **个人助手与 Hy-Memory 扩展点：**
  - 提供可扩展的 `MemoryStore`（`LocalSqliteMemoryStore` + 可选 `Tencent-Hunyuan/Hy-Memory` 的 `HyMemorySdkAdapter`）及简化版 OpenClaw 风格 `AssistantSkill` + `AssistantOrchestrator`。

---

## 架构概览与技术栈

```text
React 18 + TypeScript + Tailwind + Recharts 管理台 (frontend/，7 个视图，zh-CN / en-US)
        │  REST / JSON (/api/v1/*)
        ▼
FastAPI + APScheduler 单 Worker 服务 (backend/)
  ├── 平台连接器 (小红书 xhshow + 扫码鉴权 / Mock / RSS Stub)
  ├── 防风控调度与去重引擎 (SQLite WAL 15 张表 + 本地图片缓存)
  ├── 多模态 LLM 摘要与提示词版本管理 (OpenAI 兼容 / Anthropic 兼容)
  ├── 多渠道推送分发器 (Email SMTP / 飞书 / 钉钉 / 企业微信 / Slack)
  ├── 配置导入导出 (v1 JSON 导出 / Dry-Run 预检导入)
  └── 扩展能力 (Hy-Memory 适配器 & OpenClaw 风格 Assistant Skills)
```

- **后端技术栈：** Python 3.12+、FastAPI、SQLAlchemy 2 (Async) + `aiosqlite`、Pydantic v2、APScheduler + `croniter`、`xhshow`、`httpx`、`openai`、`segno`。
- **前端技术栈：** React 18、TypeScript、Vite 6、Tailwind CSS、Recharts、Lucide Icons、Playwright（端到端验证与扫码登录浏览器 Worker）。

---

## 快速开始与部署

> **WSL2 / Linux PATH 提示：** 若在 WSL2 中运行，请确保 Linux 版本的 Node.js 与 `uv` 位于 Windows `/mnt/*` 路径之前：
> ```bash
> export PATH="$HOME/.nvm/versions/node/<version>/bin:$HOME/.local/bin:$PATH"
> ```

### 1. 本地开发与验证（WSL2 / Linux）

```bash
# 运行后端单元测试与集成测试
cd backend
uv sync --dev
uv run pytest -v

# 同时启动后端 (:8000) 与前端 Vite 开发服务器 (:5173)
cd ..
./scripts/dev.sh

# 运行完整端到端验证（后端测试 + 前端构建 + Playwright UI 检查）
bash scripts/verify_e2e.sh              # 可选 --skip-playwright 跳过浏览器检查
```

### 2. 本地 Ubuntu 生产环境模拟（WSL2 / Linux）

构建 `frontend/dist` 并启动单进程 FastAPI 服务，同时托管 API 与生产版前端页面（访问 `http://127.0.0.1:8000`）：

```bash
./scripts/simulate_ubuntu_prod.sh
```

### 3. Docker Compose 部署

```bash
docker compose -f deploy/docker/docker-compose.yml up -d --build
```

### 4. Ubuntu 云服务器部署（`systemd` + `nginx`）

请参阅 [`deploy/ubuntu/README.md`](deploy/ubuntu/README.md)，了解自动化安装脚本（`deploy/ubuntu/setup.sh`）、`xhs-radar.service` 与 `nginx.conf` 配置方法。

### 5. 通过 Tailscale 实现私有 HTTPS 安全访问（推荐）

将 XHS Radar 严格绑定在 `127.0.0.1:8000`，无需在云服务器防火墙开放任何公网端口，即可通过 Tailscale MagicDNS 私有 HTTPS 安全访问管理台。请参阅 [`deploy/tailscale/README.md`](deploy/tailscale/README.md) 与 `deploy/tailscale/setup-tailscale.sh`。

### 6. CI/CD 自动部署与远程手动更新

- **GitHub Actions (Tailscale)：** [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) 会在代码推送至 `main` 分支时自动执行后端测试与前端构建，随后通过 Tailscale SSH 使用 `rsync` 同步代码与构建产物并执行 `deploy/ubuntu/update.sh`。
- **手动远程更新：** 可直接通过 SSH 将本地代码同步至目标服务器并更新：`bash scripts/deploy_remote.sh [ssh-host-alias]`。

---

## 环境变量配置概览（`.env.example`）

复制 [`.env.example`](.env.example) 为 `.env` 即可进行本地环境变量覆盖。`backend/app/config.py` 支持的核心配置项如下：

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | 服务监听地址与端口 |
| `DATABASE_URL` | `sqlite+aiosqlite:///.../data/xhs_radar.db` | SQLite WAL 数据库连接字符串 |
| `ENABLE_SCHEDULER` | `true` | 是否启用进程内 APScheduler（必须配合 `--workers 1` 运行） |
| `SERVE_FRONTEND_DIST` | `false`（生产/模拟为 `true`） | 是否由 FastAPI 直接托管构建后的 `frontend/dist` |
| `CRAWL_ENABLE_PACING` | `true` | 是否启用防风控抓取节奏控制与冷却保护 |
| `LLM_TIMEOUT_SECONDS` | `120.0` | 默认 LLM HTTP 请求超时时间（秒） |
| `MEDIA_DIR` | `<repo>/data/media` | 本地笔记图片缓存根目录 |
| `DOWNLOAD_NOTE_IMAGES` | `true` | 采集或刷新笔记时是否自动下载配图 |
| `REPORT_MAX_IMAGES_PER_NOTE` | `6` | 多模态报告中单篇笔记最多附带的图片数 |
| `REPORT_MAX_TOTAL_IMAGES` | `40` | 单份多模态报告请求最多附带的总图片数 |
| `ALLOW_EXTRACTIVE_FALLBACK` | `false` | LLM 调用失败时是否降级为规则抽取摘要 |
| `MEMORY_*` | *（未设置）* | 可选的 `Hy-Memory` SDK LLM 与 Embedder 端点配置 |

---

## 安全注意事项（`docs/secret.md`）

**重要提示：** `docs/secret.md`、`.env` 与本地数据库文件（`data/*.db`）包含私密凭据（API Key、小红书 Cookie、SMTP/Webhook 密钥等）。
- 上述文件均已在 `.gitignore` 中明确排除，**严禁** 暂存、提交到 Git 或复制到源码、测试与文档中。
- 如需在不提交 Git 的前提下将本地密钥导入运行时 SQLite 数据库，请使用仅限本地运行的辅助脚本（`scripts/seed_from_secret.py`），或直接在 Web 管理台的 **设置与扩展** 页面中录入。
- 所有读取接口均会对敏感字段（`api_key`、`cookie_str`、SMTP `password`、Webhook `secret` 及 Webhook URL 中的 Token）进行脱敏掩码处理。

---

## 相关文档

- **[English README](README.md)** — 英文版项目说明。
- **[用户使用手册（图文版） (`docs/user-manual.md`)](docs/user-manual.md)** — 简体中文操作指南，涵盖小红书鉴权、自定义 LLM 提示词、通知渠道配置、Tailscale 安全登录与完整实战实例。
- [Ubuntu 云服务器部署指南](deploy/ubuntu/README.md) — `systemd`、`nginx`、HTTPS 与 SQLite WAL 备份说明。
- [Tailscale 私有安全访问指南](deploy/tailscale/README.md) — 通过 Tailscale Serve 配置零信任私有 HTTPS 访问。
- [GitHub 开源生态调研报告](docs/research-report.md) — 生态方案对比、签名与鉴权深度分析（`xhshow` vs Playwright）、开源协议矩阵与架构选型建议。
- [分阶段开发计划](docs/development-plan.md) — 系统架构、里程碑路线图（`M1`–`M4`）、验证矩阵、风险缓解与云端/Tailscale 发布方案。
- [产品需求文档（PRD）](docs/prd.md) — 功能与非功能规格（`R1`–`R5`）、SQLite 数据表结构、热度计算公式、REST API 契约、交互流程及 `Hy-Memory` / 助手扩展设计。
