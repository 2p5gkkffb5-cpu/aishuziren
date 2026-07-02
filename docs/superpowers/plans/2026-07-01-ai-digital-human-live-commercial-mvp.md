# AI Digital Human Live Commercial MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local, demonstrable AI digital human live-streaming MVP for food group-buying coupons, then harden it toward Douyin-capable 24x7 commercial operation.

**Architecture:** Continue from the existing `ai-live-mvp` Python project. Keep the current standard-library realtime server until the demo loop is stable, then migrate the backend to FastAPI and the workbench to React/Vite or Next.js. Digital human rendering remains an adapter boundary: Mock for local testing, MuseTalk/SaaS/other mature engines for real avatar output.

**Tech Stack:** Python 3.11, SQLite for current MVP persistence, DeepSeek-compatible LLM API, OBS browser sources, FFmpeg/OBS/official platform push paths, later FastAPI + React/TypeScript + PostgreSQL/Redis.

---

## Current Verified State

- `ai-live-mvp/scripts/run_247.py` can compose and supervise Mock Avatar, realtime workbench, and optional FFmpeg RTMP pusher.
- `ai-live-mvp/app/database.py` persists product records and live settings in SQLite.
- `ai-live-mvp/app/realtime.py` serves the current web workbench, OBS pages, product switching, mock comments, speech forwarding, fallback state, and admin-token-protected APIs.
- `ai-live-mvp/app/content.py` can use the configured LLM for product Q&A and falls back to template answers.
- `ai-live-mvp/scripts/run_musetalk_avatar_service.py` is a bridge scaffold, not a verified commercial digital human.
- Verified commands currently passing:
  - `py -m compileall app scripts`
  - `py scripts\self_check_database.py`
  - `py scripts\self_check_realtime.py`
  - `py scripts\self_check_247.py`
  - `py scripts\self_check_llm.py`

## Not Completed Yet

- No real Douyin live push has been verified.
- No real authorized avatar model/video has been verified.
- No real TTS provider has been integrated into the realtime path.
- No real comment ingestion from Douyin has been integrated.
- Workbench is still a single server-rendered HTML page, not the final React/TypeScript product console.
- SQLite is sufficient for MVP, but commercial deployment should move to PostgreSQL with migrations.

## Target Architecture Overview

```text
Workbench UI
  -> Backend API
    -> Product database
    -> Script generation service
    -> Comment and intent service
    -> Live task scheduler
    -> TTS adapter
    -> Avatar adapter
    -> OBS/FFmpeg push adapter
    -> Logs and health monitor

OBS/Program output
  -> Avatar page
  -> Product card
  -> Status and fallback overlays
  -> Platform push path
```

## Core Modules

- `product_store`: product CRUD and product selection.
- `database`: persistence for products, settings, scripts, comments, events, and later jobs.
- `content`: LLM prompt construction, compliance rules, cached script and Q&A generation.
- `intent`: comment intent classification and action mapping.
- `tts`: TTS provider adapter, with local fallback.
- `avatar`: digital human service client and health checks.
- `realtime`: current local workbench and OBS output server.
- `live247`: service composition for 24x7 local runtime.
- `rtmp`: FFmpeg command construction for platform push.
- `supervisor`: process restart and backoff.

## Data Flow

```text
Product input
  -> Database
  -> Script generation and cache
  -> TTS audio
  -> Avatar service speak/render
  -> OBS browser source
  -> FFmpeg/OBS/platform push

Comment input
  -> Intent classification
  -> Rule/action priority
  -> Product switch or Q&A
  -> Speech queue
  -> Avatar output
```

## MVP API Design

Current APIs:

- `GET /api/status`: runtime status, protected when `ADMIN_TOKEN` is set.
- `GET /api/deals`: product list, protected when `ADMIN_TOKEN` is set.
- `POST /api/deals/switch`: switch active product.
- `POST /api/comments/mock`: add simulated comment.
- `POST /api/speak`: manually trigger avatar speech.
- `POST /api/avatar/source`: configure avatar source URL.
- `POST /api/avatar/health`: check avatar service health.
- `POST /api/fallback/on`: enable fallback.
- `POST /api/fallback/off`: disable fallback.

Next APIs:

- `POST /api/scripts/generate`: generate and cache product live script.
- `GET /api/scripts?deal_id=...`: list cached scripts.
- `POST /api/comments/intent`: classify one comment and return action.
- `GET /api/logs`: read recent runtime events.
- `POST /api/live-tasks/start`: start product rotation task.
- `POST /api/live-tasks/stop`: stop product rotation task.
- `GET /api/stream/config`: read push config with secrets redacted.
- `POST /api/stream/config`: update push config.

## Database Table Design

Current SQLite tables:

- `deals`: coupon products seeded from `data/deals.csv`.
- `live_settings`: key-value runtime settings.

Next SQLite/PostgreSQL tables:

- `products`: normalized product data with category, media, price, rules, priority, enabled flag.
- `script_templates`: reusable prompt and speech templates.
- `generated_scripts`: cached generated scripts by product and template version.
- `comments`: ingested or simulated comments.
- `comment_intents`: classified comment intent and action.
- `live_tasks`: running task definitions and rotation policy.
- `runtime_events`: logs, errors, recoveries, and operator actions.
- `stream_configs`: redacted push configuration metadata.

## Frontend Page Structure

Current workbench pages inside one HTML shell:

- Overview
- Products
- Comments
- Speech
- Avatar
- OBS
- Fallback
- Guide
- System

Target React workbench pages:

- Dashboard
- Product Management
- Live Room Management
- Digital Human Management
- Script Template Management
- Comment and Intent Rules
- Script Generation
- Live Task Orchestration
- Stream Configuration
- Runtime Monitor
- Log Center
- Guide
- System Settings

## AI Script Generation Prompt

System prompt:

```text
你是美食团购直播间的 AI 数字人主播。只能基于商品资料生成口播。
必须口语化、简短、稳定、合规。不要编造价格、有效期、退款、预约、门店权益。
不要使用禁用词，不要夸大宣传。规则不确定时说“以页面券面规则为准”。
```

User prompt fields:

```text
商品名称、分类、简介、核心卖点、价格、优惠信息、团购券规则、门店、有效期、适用人群、禁用词、直播目标。
```

Expected output:

```json
{
  "segments": [
    {"kind": "opening", "text": "..."},
    {"kind": "package", "text": "..."},
    {"kind": "price", "text": "..."},
    {"kind": "rules", "text": "..."},
    {"kind": "call_to_action", "text": "..."}
  ]
}
```

## Comment Intent Logic

Initial deterministic rules:

- Contains `换` or `讲一下` plus product alias: `switch_product`.
- Contains `多少钱` or `价格`: `answer_price`.
- Contains `优惠`: `answer_discount`.
- Contains `怎么买`: `answer_purchase`.
- Contains `几个人`: `answer_people`.
- Contains `哪里` or `地址` or `门店`: `answer_location`.
- Contains `有效期`: `answer_valid_time`.
- Contains `退` or `退款`: `answer_refund`.
- Contains `还有别的吗`: `next_product`.
- Otherwise: `general_qa`.

LLM enhancement:

- Use LLM only when deterministic rules do not match.
- Cache intent result by normalized comment text.
- If LLM fails, route to `general_qa` with conservative fallback answer.

## Push Plan

- Local preview: OBS browser source loads `/obs/program`.
- Internal demo: OBS composes avatar, product card, and status overlays.
- Douyin path: use Douyin Live Companion or official RTMP capability when available.
- FFmpeg path: only push to RTMP URL/key provided by platform or live companion; do not invent Douyin private APIs.
- Verification requires a real RTMP target and test broadcast evidence.

## Task 1: Admin Token Hardening

**Files:**
- Modify: `ai-live-mvp/app/realtime.py`
- Modify: `ai-live-mvp/app/runtime_config.py`
- Modify: `ai-live-mvp/app/live247.py`
- Modify: `ai-live-mvp/scripts/run_realtime.py`
- Modify: `ai-live-mvp/scripts/self_check_realtime.py`
- Modify: `ai-live-mvp/scripts/self_check_247.py`
- Modify: `ai-live-mvp/.env.example`
- Modify: `ai-live-mvp/README.md`

- [x] **Step 1: Write failing auth test**

Run: `py scripts\self_check_realtime.py`
Expected before implementation: `TypeError: build_server() got an unexpected keyword argument 'admin_token'`

- [x] **Step 2: Implement API token enforcement**

Behavior:

```text
If admin_token is empty: keep local development behavior.
If admin_token is set: require X-Admin-Token or ?token= for /api/*.
Do not require token for /obs/* pages so OBS can load browser sources.
```

- [x] **Step 3: Verify auth behavior**

Run: `py scripts\self_check_realtime.py`
Expected: `realtime self-check passed`

## Task 2: Product Schema Expansion

**Files:**
- Modify: `ai-live-mvp/app/models.py`
- Modify: `ai-live-mvp/app/database.py`
- Modify: `ai-live-mvp/data/deals.csv`
- Modify: `ai-live-mvp/scripts/self_check_database.py`

- [ ] **Step 1: Add failing database self-check**

Add assertions that product records include:

```python
assert deal.category
assert deal.description
assert deal.discount_info
assert deal.target_people
assert deal.live_priority >= 0
assert deal.enabled is True
```

Run: `py scripts\self_check_database.py`
Expected: failure because existing `Deal` does not include these fields.

- [ ] **Step 2: Expand `Deal` model**

Add fields with backward-compatible defaults:

```python
category: str = ""
description: str = ""
discount_info: str = ""
target_people: str = ""
live_priority: int = 0
enabled: bool = True
```

- [ ] **Step 3: Update database schema**

Add columns to `deals` creation and load/save conversions.

- [ ] **Step 4: Update seed CSV**

Add the new columns for D001, D002, D003.

- [ ] **Step 5: Verify**

Run:

```bash
py scripts\self_check_database.py
py scripts\init_database.py --db output\live.db --csv data\deals.csv
```

Expected: self-check passes and database imports 3 products.

## Task 3: Script Generation Cache

**Files:**
- Modify: `ai-live-mvp/app/database.py`
- Create: `ai-live-mvp/app/script_service.py`
- Create: `ai-live-mvp/scripts/self_check_scripts.py`

- [ ] **Step 1: Write failing script cache check**

Expected behavior:

```python
script = service.generate_for_deal("D001")
again = service.generate_for_deal("D001")
assert script.script_id == again.script_id
assert len(script.segments) >= 5
```

- [ ] **Step 2: Add generated script persistence**

Store `deal_id`, `template_version`, `segments_json`, `created_at`.

- [ ] **Step 3: Use existing `app.content.generate_script` and LLM-backed Q&A**

Use template generation first for deterministic MVP. LLM script generation can be added behind a config flag after cache is proven.

- [ ] **Step 4: Verify**

Run: `py scripts\self_check_scripts.py`
Expected: script cache self-check passes.

## Task 4: Comment Intent Rules

**Files:**
- Create: `ai-live-mvp/app/intent.py`
- Create: `ai-live-mvp/scripts/self_check_intent.py`
- Modify: `ai-live-mvp/app/realtime.py`

- [ ] **Step 1: Write failing intent tests**

Cases:

```python
assert classify_comment("换商品 D002").action == "switch_product"
assert classify_comment("这个多少钱").action == "answer_price"
assert classify_comment("门店在哪里").action == "answer_location"
assert classify_comment("能不能退款").action == "answer_refund"
```

- [ ] **Step 2: Implement deterministic classifier**

Use keyword rules first. Do not call LLM in this task.

- [ ] **Step 3: Connect mock comment action endpoint**

Add API:

```text
POST /api/comments/handle
```

It classifies the comment and updates runtime state with the selected action.

- [ ] **Step 4: Verify**

Run:

```bash
py scripts\self_check_intent.py
py scripts\self_check_realtime.py
```

Expected: both pass.

## Task 5: Real TTS Adapter

**Files:**
- Modify: `ai-live-mvp/app/tts.py`
- Create: `ai-live-mvp/app/tts_adapter.py`
- Create: `ai-live-mvp/scripts/self_check_tts.py`

- [ ] **Step 1: Write failing TTS adapter check**

Expected:

```python
audio = synthesize_text("测试播报", output_dir)
assert audio.path.exists()
assert audio.duration_ms > 0
```

- [ ] **Step 2: Implement Windows local TTS fallback**

Use `System.Speech` via PowerShell for local demo. Keep the adapter boundary so a commercial TTS provider can replace it.

- [ ] **Step 3: Wire realtime speak to TTS output metadata**

Keep avatar forwarding text-based until real avatar service consumes audio.

- [ ] **Step 4: Verify**

Run: `py scripts\self_check_tts.py`
Expected: WAV file created.

## Task 6: Workbench Migration Decision

**Files:**
- Create: `docs/workbench-migration-decision.md`

- [ ] **Step 1: Document current single-file workbench limits**

Record that `app/realtime.py` embeds HTML, CSS, JS, and backend in one file.

- [ ] **Step 2: Decide frontend target**

Recommended target:

```text
frontend: React + TypeScript + Vite
backend: FastAPI
database: PostgreSQL later, SQLite for MVP
```

- [ ] **Step 3: Define migration boundary**

Keep current `/obs/*` pages stable while moving operator UI to React.

- [ ] **Step 4: Verify**

Run: documentation review. No code behavior changes.

## Task 7: Final MVP Verification Gate

**Files:**
- Create: `ai-live-mvp/scripts/self_check_flow.py`
- Create: `docs/security-self-check.md`
- Create: `docs/mvp-runbook.md`

- [ ] **Step 1: Implement flow self-check**

Flow:

```text
initialize database
start mock avatar
start realtime server on random port
load /console
load /obs/program
switch D001 -> D002
send mock comment
send speak command
check avatar received text
```

- [ ] **Step 2: Implement security self-check report**

Include:

```text
secret tracking status
auth status
subprocess usage
network URL boundaries
known open risks
```

- [ ] **Step 3: Write runbook**

Include local demo command, OBS setup, RTMP setup, admin token, and rollback.

- [ ] **Step 4: Verify**

Run:

```bash
py -m compileall app scripts
py scripts\self_check_database.py
py scripts\self_check_realtime.py
py scripts\self_check_247.py
py scripts\self_check_llm.py
py scripts\self_check_flow.py
```

Expected: all pass before calling the first-stage MVP demonstrable.

## Execution Recommendation

Use inline execution for the next two tasks because they touch shared model/database/runtime files and should be reviewed tightly after each self-check:

1. Product schema expansion.
2. Script generation cache.

After those pass, use subagent-driven execution for independent adapters:

1. Intent rules.
2. TTS adapter.
3. Runbook and security report.
