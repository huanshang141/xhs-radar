# GitHub Open-Source Research Report: Xiaohongshu Retrieval, Authentication & Ecosystem Architecture

**Project:** XHS Radar (Xiaohongshu Trend Intelligence & Periodic Reporting Platform)  
**Verification Date:** 2026-12-05  
**Scope:** Evaluation of GitHub open-source Xiaohongshu projects, authentication and anti-bot signing mechanisms, licensing/maintenance risk, and architectural recommendation for cloud VPS deployment.

---

## 1. Executive Summary

Building a reliable, scheduled Xiaohongshu (`https://www.xiaohongshu.com`) trend intelligence and periodic reporting service on an Ubuntu cloud server (and simulated locally in WSL2) requires solving three coupled engineering challenges:

1. **Authentication & Request Signing:** Xiaohongshu's `edith.xiaohongshu.com` web APIs enforce dynamic per-request cryptographic header signatures (`x-s`, `x-s-common`, `x-t`, `x-rap-param`, trace headers) coupled to browser session cookies (`a1`, `web_session`, `webId`, `gid`, `id_token`).
2. **Cloud Headless Deployability:** Solutions that rely on a persistent headed Chrome/Chromium GUI or local desktop browser extension are brittle, memory-heavy, and difficult to operate unattended on a low-cost Ubuntu VPS.
3. **Sustainability, Licensing & Extensibility:** A production system cannot depend on archived crawlers or copyleft-incompatible wrappers, and should isolate platform-specific retrieval behind a `PlatformConnector` abstraction so future content sources and a personal assistant bot (`Tencent-Hunyuan/Hy-Memory`) can be added cleanly.

**Primary Architectural Recommendation:**  
Adopt a **hybrid pure-Python `xhshow` + Cookie/`curl` Import architecture** behind a `PlatformConnector` interface:
- Use **`Cloxl/xhshow` (MIT, pure Python)** as the primary request signing engine (`x-s`, `x-s-common`, `x-t`, `x-b3-traceid`, `x-xray-traceid`, `xy-direction`, `x-rap-param`) over `httpx.AsyncClient` with per-credential `SessionManager` state.
- Provide a **resilient `curl` / cookie importer** that accepts browser-copied `curl` requests, raw cookie strings, or JSON dicts, strips stale transient signature headers, and preserves stable browser fingerprint headers (`user-agent`, `sec-ch-ua*`, `origin`, `referer`, `accept-language`).
- Implement **graceful degradation** between search cards (`/api/sns/web/v1/search/notes`), feed details (`/api/sns/web/v1/feed`), and secondary SEO note detail lookups (`/api/sns/web/worldcup/note/seo`), paired with deterministic auth-health classification (`valid`, `expired`, `rate_limited`, `error`).
- Use **Playwright storage import** strictly as an optional operator convenience for refreshing cookies rather than a mandatory runtime dependency for every scheduled crawl.

---

## 2. Verified GitHub Open-Source Landscape (as of 2026-12-05)

All repository metrics below were verified directly via GitHub API queries (`gh api` / `gh search`) on **2026-12-05**.

### 2.1 Comparative Matrix

| Repository | Stars | Primary Language | License | Last Pushed / Status | Auth & Signing Mechanism | Core Focus | Suitability for XHS Radar |
|---|---:|---|---|---|---|---|---|
| [`NanmiCoder/MediaCrawler`](https://github.com/NanmiCoder/MediaCrawler) | 72,187 | N/A (Archived) | N/A | **2026-12-04 (Archived / Discontinued)** | Playwright browser context + in-page JS signing | Multi-platform crawler (XHS, Douyin, Bilibili, etc.) | **Disqualified as dependency.** Permanently archived; no upstream security or anti-bot fixes. |
| [`Panniantong/Agent-Reach`](https://github.com/Panniantong/Agent-Reach) | 117,218 | Python | Active | **2026-12-05 (Active)** | Delegates XHS to OpenCLI via local Chrome / Node browser | Multi-platform internet reachability CLI for AI agents | **Reference only.** Heavy local Chrome/Node coupling makes unattended Linux cloud VPS cron execution fragile. |
| [`xpzouying/xiaohongshu-mcp`](https://github.com/xpzouying/xiaohongshu-mcp) | 17,474 | Go | Apache-2.0 | **2026-11-30 (Active)** | Go headless browser automation + companion `x-mcp` Chrome extension | MCP server for AI clients (search, inspect, publish) | **Complementary / Alternative.** Strong for interactive Claude/Cursor MCP use, but Go binary + browser session model fits less naturally into a Python FastAPI/SQLAlchemy/LLM pipeline. |
| [`JoeanAmier/XHS-Downloader`](https://github.com/JoeanAmier/XHS-Downloader) | 13,517 | JS / Python | GPL-3.0 | **2026-11-25 (Active)** | Cookie-based HTTP + Tampermonkey userscript + MCP/API | Watermark-free image/video media archiving | **Not suitable as core dependency.** Focuses on media downloads rather than search/trend analytics; **GPL-3.0 copyleft** constrains distribution flexibility. |
| [`ZJU-REAL/Easel`](https://github.com/ZJU-REAL/Easel) | 5,126 | Python | Apache-2.0 | **2026-12-05 (Active)** | OpenClaw-powered social media creator agent (113 skills) | End-to-end creator workflow (discover, plan, create, publish, attribute) | **Architectural inspiration.** Validates the OpenClaw-style `AssistantSkill` + `AssistantOrchestrator` extension design (Requirement R5). |
| [`ReaJason/xhs`](https://github.com/ReaJason/xhs) | 2,245 | Python | MIT | **2025-07-01 (Semi-dormant)** | Playwright evaluating `window._webmsxyw` or external sign server | Python SDK wrapping Xiaohongshu web APIs | **Reference for API shapes.** Semi-dormant; upstream `x-s` and `x-rap-param` anti-bot changes outpaced its last update. |
| [`Cloxl/xhshow`](https://github.com/Cloxl/xhshow) | 1,126 | Python | MIT | **2026-06-11 (Active, PyPI `0.2.0`)** | **Pure-Python cryptographic signing** + `SessionManager` | Dedicated signature & header generator for `edith.xiaohongshu.com` | **Recommended primary signer.** Zero browser overhead, MIT license, clean Python integration, up-to-date header coverage (`x-rap-param`, `XYS_`). |

### 2.2 Ecosystem Memory & Assistant Reference

| Repository | Stars | Primary Language | License | Last Pushed / Status | Relevance to XHS Radar |
|---|---:|---|---|---|---|
| [`Tencent-Hunyuan/Hy-Memory`](https://github.com/Tencent-Hunyuan/Hy-Memory) | 2,065 | Python | Apache-2.0 | **2026-11-21 (Active)** | Three-layer memory architecture (`Hy-Memory-30B-A3B`, `hy-memory` SDK with `lite`/`pro`/`ultra` modes, `MemHub`), supporting `chat` (L0–L7 dual-process hierarchy), `working`, and `coding` scenes. Directly informs Requirement R5's `MemoryStore` and `HyMemorySdkAdapter` extension points. |

---

## 3. Detailed Project Evaluations

### 3.1 `NanmiCoder/MediaCrawler`
- **Strengths:** Historically the highest-visibility open-source reference for multi-platform Chinese social media scraping; demonstrated clean separation of store backends and browser context signing.
- **Limitations:** **Archived/discontinued as of 2026-12-04.** Relying on an unmaintained crawler in a domain with frequent anti-bot rotations introduces guaranteed breakage. Furthermore, its Playwright-per-run model incurs significant RAM/CPU overhead on small cloud instances.

### 3.2 `Panniantong/Agent-Reach`
- **Strengths:** Massive community adoption (117k+ stars) as an agent connectivity layer across web platforms.
- **Limitations:** For Xiaohongshu, it delegates to OpenCLI driving a local Chrome/Node environment. While convenient on a developer laptop where a logged-in desktop browser is already open, running GUI-coupled Chrome relays inside headless systemd services on Ubuntu VPS servers requires Xvfb/remote-debugging plumbing and lacks fine-grained structured note/snapshot telemetry.

### 3.3 `xpzouying/xiaohongshu-mcp`
- **Strengths:** Actively maintained Go implementation (Apache-2.0) with 17.4k stars, providing a clean Model Context Protocol (MCP) surface and a companion Chrome extension (`x-mcp`) for cookie synchronization.
- **Limitations:** Designed primarily around interactive agent tool calls and content publishing rather than continuous scheduled topic ingestion, SQLite engagement time-series snapshots, and multi-LLM batch summarization. Integrating a Go subprocess + Chromium runtime adds operational complexity compared to a pure-Python HTTP signer.

### 3.4 `JoeanAmier/XHS-Downloader`
- **Strengths:** Mature utility for extracting clean media URLs and downloading high-resolution note assets, augmented by a Tampermonkey script and MCP/API modes.
- **Limitations:** Problem domain mismatch—XHS Radar prioritizes keyword search, metadata/engagement deltas, deduplication, and LLM report generation rather than bulk media file archiving. Additionally, **GPL-3.0** imposes strong copyleft obligations on any tightly linked codebase.

### 3.5 `ZJU-REAL/Easel`
- **Strengths:** Active Apache-2.0 Python project showcasing 113 modular OpenClaw skills for social media operations.
- **Limitations:** Built for content *creators* (ideation, drafting, publishing, attribution) rather than *intelligence monitoring* and periodic digests. However, its skill registry pattern provides an exact blueprint for XHS Radar's future `AssistantSkill` and `AssistantOrchestrator` layer.

### 3.6 `ReaJason/xhs`
- **Strengths:** Clean MIT-licensed Python API wrapper that documented core endpoints (`/api/sns/web/v1/search/notes`, `/api/sns/web/v1/feed`, `/api/sns/web/v1/user/selfinfo`).
- **Limitations:** Last pushed `2025-07-01`. Modern `edith.xiaohongshu.com` endpoints enforce updated `x-s` (`XYS_`) structures and `x-rap-param` headers on search/feed calls, causing legacy signers without active signature updates to fail with HTTP `406` or `461`.

### 3.7 `Cloxl/xhshow`
- **Strengths:** Focused, lightweight MIT-licensed Python package (`xhshow==0.2.0` on PyPI) dedicated exclusively to reverse-engineered cryptographic request signing for Xiaohongshu's `edith.xiaohongshu.com` APIs.
  - Generates `x-s` (`XYS_` and `XYW_` formats), `x-s-common`, `x-t`, `x-b3-traceid`, `x-xray-traceid`, `x-mns`, `xy-direction`, and `x-rap-param` (`x_rap=True` for search and feed endpoints).
  - Includes `SessionManager` to maintain consistent session/device derivation across sequential requests tied to the same `a1` cookie.
  - Zero browser runtime overhead (<50 MB RAM for the entire backend worker vs >500 MB per headless Chromium tab).
- **Limitations:** Does not execute login/captcha flows on its own; requires valid browser-derived cookies (`a1`, `web_session`, `id_token`, etc.) supplied by the operator.

---

## 4. Deep Technical Analysis: Xiaohongshu Auth & Anti-Bot Architecture

### 4.1 Web Cookie Lifecycle & Identity Tokens

Requests to `https://edith.xiaohongshu.com/api/sns/web/...` rely on a set of interdependent cookies established during web login (`xhs-pc-web`):

| Cookie Key | Role | Sensitivity & Lifecycle |
|---|---|---|
| `a1` | Primary device/browser fingerprint seed used directly as an input to `x-s` and `x-s-common` signature generation. | Critical. Changing `a1` invalidates signature binding; long-lived but tied to user-agent consistency. |
| `web_session` | Authenticated user session token issued after QR/SMS login. | High. Expires periodically or upon risk-control invalidation; yields `401` / code `-100` when stale. |
| `id_token` | Signed JWT-like identity token (`XHSID...`) bound to the logged-in account on web requests. | High. Required alongside `web_session` for personalized search and authenticated endpoints. |
| `webId` / `gid` | Auxiliary browser/device identifiers generated by web SDKs. | Medium. Improves request legitimacy and reduces anomaly scoring. |
| `xsecappid` | Application identifier (`xhs-pc-web`). | Low/Static. Must match the desktop web signing profile. |
| `abRequestId` / `webBuild` / `loadts` | Feature-flag, frontend build version, and session load timestamp metadata. | Medium. Should match realistic recent desktop web builds. |

### 4.2 Cryptographic Request Signing vs. Browser JS Evaluation

Xiaohongshu validates every sensitive API call (`search/notes`, `v1/feed`, `user/selfinfo`, `worldcup/note/seo`) against signed headers derived from the request URI, query parameters or JSON body, timestamp, and `a1` cookie:

| Header | Purpose | Behavior Across Approaches |
|---|---|---|
| `x-s` | Primary payload + URI cryptographic signature (`XYS_...` on modern desktop web; `XYW_...` legacy). | **Playwright:** Evaluates `window._webmsxyw` inside live DOM.<br>**`xhshow`:** Computes `XYS_`/`XYW_` deterministically in pure Python. |
| `x-s-common` | Encoded environment/device telemetry fingerprint tied to `a1` and `b1`. | **`xhshow`:** Generates matching structured base64 payload aligned with `SessionManager`. |
| `x-t` | Millisecond epoch timestamp synchronized with `x-s`. | Must be generated fresh per request; replaying a copied `curl` header eventually fails replay/skew checks. |
| `x-rap-param` | Additional anti-scraping parameter enforced on high-value endpoints (`/api/sns/web/v1/search/notes`, `/api/sns/web/v1/feed`). | Supported natively by `xhshow` (`x_rap=True`). |
| `x-b3-traceid` / `x-xray-traceid` / `xy-direction` | Distributed tracing and request direction metadata expected by `edith.xiaohongshu.com` edge gateways. | Generated per request by `xhshow` (`SessionManager`). |

**Why Pure-Python `xhshow` Outperforms Browser Evaluation for Scheduled Backend Jobs:**
1. **Memory & Latency:** Pure-Python signing adds ~1–3 ms per request with negligible memory, allowing an inexpensive 1–2 GB Ubuntu VPS to run FastAPI, APScheduler, SQLite, and frontend static serving concurrently.
2. **No Browser Zombie Processes:** Eliminates Chromium crash recovery, `/dev/shm` exhaustion in Docker/WSL, and headless fingerprint leaks (`HeadlessChrome` UA flags, WebGL mismatches).
3. **Clean Re-Signing of Imported `curl` Commands:** Operators commonly copy a working request as `curl` from Chrome DevTools. Because copied `x-s`, `x-t`, and `x-s-common` values are bound to the original timestamp and endpoint, **replaying static headers fails**. A `curl` parser that extracts `cookie_str` + stable headers (`user-agent`, `sec-ch-ua*`, `origin`, `referer`, `accept-language`) while stripping transient signature headers allows `xhshow` to sign arbitrary future search queries and detail requests dynamically.

### 4.3 Endpoint Behavior & `xsec_token` Propagation

1. **Keyword Search (`POST /api/sns/web/v1/search/notes`)**:
   - Returns note cards (`id`, `note_card.display_title`, `user`, `interact_info`, `cover`, `type`) and an **`xsec_token`** per item.
   - Canonical web URLs require appending `?xsec_token={url_encoded_token}&xsec_source=pc_search` to `https://www.xiaohongshu.com/explore/{note_id}` so users clicking links from reports or the Web UI can open notes reliably without triggering immediate gate blocks.
2. **Primary Note Detail (`POST /api/sns/web/v1/feed`)**:
   - Requires `source_note_id` and `xsec_token` to retrieve full `desc` body text, hashtags (`tag_list`), and exact publish timestamp (`time`).
3. **Secondary SEO Note Lookup (`POST /api/sns/web/worldcup/note/seo`)**:
   - Accepts `{"note_ids": [note_id]}` and provides an effective fallback detail/health-probe endpoint when `xsec_token` is absent or `/v1/feed` applies stricter per-IP rate limits.

### 4.4 Anti-Bot & Failure Mode Taxonomy

| Signal | Likely Cause | Required System Response |
|---|---|---|
| HTTP `200` + `success: true` | Healthy session & valid signature | Mark credential `valid`; ingest/update notes. |
| HTTP `401` or JSON `code: -100` | `web_session` / `id_token` expired or logged out | Mark credential `expired`; halt further crawl pages for run; surface clear alert in Web UI to re-import fresh cookie/`curl`. |
| HTTP `406`, `461`, `471` or JSON `code: 300015` / `300031` | Captcha challenge, signature mismatch, or IP/account rate-limit | Mark credential `rate_limited`; apply bounded backoff; **preserve already-fetched search card notes** (mark `CrawlRun.status = "partial"`) rather than discarding data. |
| Network timeout / DNS / 5xx | Upstream transient outage | Mark run `partial` or `failed` with diagnostic summary; retry on next scheduled window. |

---

## 5. Architectural Recommendation for XHS Radar

Based on the verified evidence above, XHS Radar adopts the following layered design:

1. **Connector Abstraction (`PlatformConnector` + `ConnectorRegistry`)**:
   - All platform-specific authentication, search, and detail fetching live behind an async interface (`verify_auth`, `search_notes`, `fetch_note_detail`) returning canonical `NormalizedNote` records.
   - Three built-in connector modes ship out of the box:
     - `xiaohongshu` / `live_api`: `XiaohongshuConnector` powered by `httpx.AsyncClient` + `xhshow` (`sign_format="xys"`, `x_rap=True` for search/feed, `/worldcup/note/seo` fallback).
     - `xiaohongshu` / `fixture`: `MockXiaohongshuConnector` providing deterministic, realistic Xiaohongshu payloads with incremental engagement updates across runs for automated testing and offline demos.
     - `rss` / `rss_stub`: `RssStubConnector` proving multi-platform extensibility with zero core pipeline changes.
2. **Operator-Friendly Credential Onboarding (`curl_parser.py`)**:
   - Web UI and API accept either a full DevTools `curl` snippet, a raw cookie string, or JSON headers.
   - Parser normalizes `cookie_str`, strips transient per-request headers (`x-s`, `x-s-common`, `x-t`, `x-b3-traceid`, `x-xray-traceid`, `xy-direction`, `x-mns`, `x-rap-param`), and masks all stored secrets on read.
3. **Conservative Rate & Degradation Policy**:
   - Pace detail requests gently, serialize concurrent crawls per `topic_id` with `asyncio.Lock`, and degrade gracefully to search-card metadata if individual detail fetches hit rate limits.
4. **Clean Future Extension Path (`R5`)**:
   - Decouple `MemoryStore` (`LocalSqliteMemoryStore` + optional `HyMemorySdkAdapter` for `Tencent-Hunyuan/Hy-Memory`) and `AssistantSkill` / `AssistantOrchestrator` (inspired by `ZJU-REAL/Easel`) behind `/api/v1/extensions/*` so the core monitoring platform ships reliably today while supporting conversational assistant evolution tomorrow.
