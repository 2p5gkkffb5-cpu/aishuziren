# TTS + EchoMimic + F2 弹幕串联文档

## 结论

当前仓库已经具备三段核心能力：

- F2 弹幕：`app/danmaku_f2.py` 把抖音直播间评论标准化后写入主控运行态。
- TTS：`app/tts_adapter.py` 统一把文本转成 WAV，当前支持 GPT-SoVITS 兼容接口和 Windows SAPI 兜底。
- EchoMimic：`scripts/run_echomimic_avatar_service.py` 已经实现 `/api/speak`，可接收主控传来的 `audio_path`，异步生成数字人视频并在 `/avatar` 播放。

正确串法是：

```text
F2 弹幕 / 商品脚本 / 人工播报
  -> ai-live-mvp 主控
  -> TTS Adapter 生成 WAV
  -> EchoMimic Avatar Service /api/speak
  -> EchoMimic 生成 latest.mp4
  -> /avatar iframe
  -> 主控 /obs/program
  -> OBS / 抖音直播伴侣
```

第一阶段不要把 F2 弹幕直接全自动播出去。先让弹幕进控制台，运营选择或系统规则筛选后再触发播报，避免低质、违规、辱骂、竞品词直接被数字人说出来。

## 架构概览

```text
Douyin Live Room
  |
  | F2 WebSocket
  v
F2DanmakuClient
  |
  | NormalizedDanmaku(author, text, raw)
  v
LiveRuntime.add_comment()
  |
  +--> 控制台弹幕列表
  |
  +--> /api/comments/handle
       |
       | classify_comment()
       v
       商品切换 / 下一商品 / 后续自动问答

LiveRuntime.speak(text)
  |
  | synthesize_text()
  v
output/audio/realtime/*.wav
  |
  | AvatarServiceClient.speak()
  v
EchoMimic /api/speak
  |
  | audio_path -> EchoMimic 推理
  v
output/echomimic_avatar/latest.mp4
  |
  v
EchoMimic /avatar
  |
  v
主控 /obs/program
```

## 核心模块拆分

| 模块 | 文件 | 职责 |
| --- | --- | --- |
| 主控服务 | `ai-live-mvp/app/realtime.py` | 控制台、OBS 页面、商品切换、弹幕状态、播报入口 |
| F2 弹幕适配 | `ai-live-mvp/app/danmaku_f2.py` | 连接抖音直播间，标准化评论 |
| TTS 适配 | `ai-live-mvp/app/tts_adapter.py` | 文本生成 WAV，返回路径、时长、provider |
| 数字人协议客户端 | `ai-live-mvp/app/avatar.py` | 主控调用数字人服务 `/api/speak` |
| EchoMimic 服务 | `ai-live-mvp/scripts/run_echomimic_avatar_service.py` | 接 WAV，排队推理，输出视频页面 |
| 24x7 守护 | `ai-live-mvp/scripts/run_247.py` | 一次拉起主控、EchoMimic、自动脚本 worker、可选 RTMP |
| 自动脚本 worker | `ai-live-mvp/scripts/run_live_task_worker.py` | 按 TTS 时长和 EchoMimic job 状态推进下一段 |

## 当前已通链路

### 1. 人工播报闭环

```text
控制台播报文本
  -> POST /api/speak
  -> TTS 生成 WAV
  -> POST EchoMimic /api/speak
  -> EchoMimic 异步生成视频
  -> OBS 页面显示 EchoMimic /avatar
```

这是最适合联调 TTS 和 EchoMimic 的链路。

### 2. 商品脚本自动播闭环

```text
/api/live/start
  -> 生成当前商品脚本队列
/api/live/tick
  -> 取下一段脚本
  -> LiveRuntime.speak(segment.text)
  -> TTS
  -> EchoMimic
  -> 根据 audio_duration_ms 计算下一段时间
```

`run_live_task_worker.py` 会检查上一段 EchoMimic job 是否 ready，再播下一段，避免视频还没生成完就继续塞新播报。

### 3. F2 弹幕进入主控

```text
F2 WebSocket
  -> normalize_chat_message()
  -> LiveRuntime.ingest_live_comment()
  -> 控制台 recent_comments
```

当前 `/api/comments/handle` 主要做弹幕意图识别和商品切换，不会自动把每条弹幕变成数字人口播。

## 还缺的最小闭环

要实现“弹幕进来后数字人回答”，最小改动是新增一个回答编排层：

```text
弹幕 comment
  -> 过滤/限流
  -> 意图识别
  -> 生成回答文本
  -> LiveRuntime.speak(answer_text)
```

建议第一版只做半自动：

1. F2 自动抓弹幕并显示。
2. 控制台选择某条弹幕。
3. 后端按当前商品信息生成回答。
4. 运营确认后调用 `/api/speak`。

第二版再做全自动：

1. 只处理高优先级意图，比如价格、地址、有效期、退款、怎么下单。
2. 每 10-20 秒最多自动回答一条。
3. 黑名单词、竞品词、辱骂、敏感内容直接丢弃。
4. EchoMimic 正在生成时不继续塞新回答。

## 数据流

### 播报请求数据

主控调用 EchoMimic 的 payload：

```json
{
  "text": "今天这张券是双人套餐，价格 39.9。",
  "audio_path": "output/audio/realtime/D900_1780000000000.wav",
  "audio_duration_ms": 4200,
  "audio_provider": "gpt-sovits",
  "deal_id": "D900",
  "deal": {
    "merchant_name": "示例商家",
    "title": "示例团购券",
    "price": "39.9",
    "original_price": "99"
  }
}
```

EchoMimic 应优先使用 `audio_path`，不要自己再合成 TTS。这样声音来源统一，口型和音频一致。

### TTS 输出契约

`synthesize_text()` 必须返回：

```python
TTSResult(
    path=Path("output/audio/realtime/xxx.wav"),
    duration_ms=4200,
    provider="gpt-sovits",
    error=""
)
```

要求：

- 输出格式优先 WAV。
- 路径必须是主控和 EchoMimic 服务都能访问的本机路径。
- `duration_ms` 要尽量准确，worker 靠它控制下一段播报时间。
- TTS 失败时可以走 Windows SAPI 或静音兜底，但状态里要能看到 `last_audio_provider`。

## API 设计

### 主控服务

| API | 方法 | 用途 |
| --- | --- | --- |
| `/console` | GET | 本地控制台 |
| `/api/status` | GET | 运行状态 |
| `/api/speak` | POST | 播报文本，触发 TTS + EchoMimic |
| `/api/comments/mock` | POST | 模拟弹幕 |
| `/api/comments/handle` | POST | 弹幕意图识别和商品切换 |
| `/api/danmaku/config` | POST | 配置 F2 live_id/cookie |
| `/api/danmaku/start` | POST | 启动 F2 |
| `/api/danmaku/stop` | POST | 停止 F2 |
| `/api/avatar/source` | POST | 设置数字人 iframe 地址 |
| `/api/avatar/job/status` | POST | 刷新 EchoMimic job 状态 |
| `/api/live/start` | POST | 启动商品脚本任务 |
| `/api/live/tick` | POST | 播下一段 |
| `/api/live/stop` | POST | 停止商品脚本任务 |
| `/obs/program` | GET | OBS 主画面 |

### EchoMimic 服务

| API | 方法 | 用途 |
| --- | --- | --- |
| `/avatar` | GET | 数字人播放页 |
| `/api/health` | GET | 健康检查 |
| `/api/status` | GET | 服务和最近 job 状态 |
| `/api/speak` | POST | 接收文本和 WAV，创建生成 job |
| `/api/jobs/{job_id}` | GET | 查看单个 job |
| `/media/latest.mp4` | GET | 最近生成视频 |

## `.env` 示例

放在 `ai-live-mvp/.env`。这部分主要给 `run_247.py` 读取，用于拉起主控、EchoMimic、F2、worker 和 RTMP：

```env
LIVE_HOST=127.0.0.1
LIVE_PORT=8765
LIVE_DB_PATH=output/live.db
ADMIN_TOKEN=

AVATAR_MODE=echomimic
AVATAR_HOST=127.0.0.1
AVATAR_PORT=9002
ECHOMIMIC_V3_DIR=D:\BaiduNetdiskDownload\echomimic_v3\echomimic_v3-250812\echomimic_v3
ECHOMIMIC_V3_MODELS_DIR=D:\BaiduNetdiskDownload\echomimic_v3\models-250810\models
ECHOMIMIC_V3_SOURCE_IMAGE=data\avatars\main_host\4shitu.png
ECHOMIMIC_V3_SEED=43

DANMAKU_PROVIDER=f2
DOUYIN_LIVE_ID=你的抖音直播间 live_id
DOUYIN_COOKIE=
DANMAKU_SHOW_MESSAGE=false

LIVE_TASK_AUTO_ENABLED=false
LIVE_TASK_TICK_SECONDS=20
LIVE_TASK_DEAL_ID=
```

注意：当前代码里 `tts_adapter.py` 直接读进程环境变量，`run_247.py --env .env` 还没有把 TTS 变量注入子进程。所以 TTS 变量不要只写 `.env`，要先在启动 shell 里设置：

```powershell
$env:TTS_PROVIDER="gpt-sovits"
$env:GPT_SOVITS_API_URL="http://127.0.0.1:9880"
$env:GPT_SOVITS_REF_AUDIO_PATH="D:\tts\ref.wav"
$env:GPT_SOVITS_PROMPT_TEXT="参考音频对应文本"
$env:GPT_SOVITS_TEXT_LANG="zh"
$env:GPT_SOVITS_PROMPT_LANG="zh"
$env:GPT_SOVITS_TEXT_SPLIT_METHOD="cut5"
$env:GPT_SOVITS_BATCH_SIZE="1"
$env:GPT_SOVITS_TIMEOUT_SECONDS="120"
```

TTS 还在训练时，可以先不设置 `TTS_PROVIDER=gpt-sovits`，系统会走 Windows SAPI 兜底，先验证 EchoMimic 和 F2 链路。后续可以补一个小改动：让 `run_247.py` 读取 `.env` 后传给 `subprocess.Popen(env=...)`，这样 TTS 配置也能统一写进 `.env`。

## 启动方式

### 方式 A：24x7 一键拉起

```powershell
cd ai-live-mvp
$env:TTS_PROVIDER="gpt-sovits"
$env:GPT_SOVITS_API_URL="http://127.0.0.1:9880"
$env:GPT_SOVITS_REF_AUDIO_PATH="D:\tts\ref.wav"
py scripts/init_database.py --db output/live.db --csv data/deals.csv
py scripts/run_247.py --env .env --print-plan
py scripts/run_247.py --env .env
```

打开：

```text
http://127.0.0.1:8765/console
http://127.0.0.1:8765/obs/program
http://127.0.0.1:9002/avatar
```

### 方式 B：分开启动，方便排错

先启动 EchoMimic：

```powershell
cd ai-live-mvp
py scripts/run_echomimic_avatar_service.py --host 127.0.0.1 --port 9002
```

再启动主控：

```powershell
cd ai-live-mvp
$env:TTS_PROVIDER="gpt-sovits"
$env:GPT_SOVITS_API_URL="http://127.0.0.1:9880"
$env:GPT_SOVITS_REF_AUDIO_PATH="D:\tts\ref.wav"
py scripts/run_realtime.py `
  --host 127.0.0.1 `
  --port 8765 `
  --avatar-source-url http://127.0.0.1:9002/avatar `
  --db-path output/live.db `
  --danmaku-provider f2 `
  --douyin-live-id 你的抖音直播间live_id
```

## 联调步骤

### 1. 自检

```powershell
cd ai-live-mvp
py scripts/self_check_tts.py
py scripts/self_check_echomimic.py
py scripts/self_check_danmaku_f2.py
py scripts/self_check_realtime.py
py scripts/self_check_247.py
```

`self_check_echomimic.py` 不跑完整 GPU 推理，只检查路径、模型目录、Python runtime 和服务协议。

### 2. 验证 TTS

在控制台“播报”页输入一句话。

观察 `/api/status`：

```text
last_audio_path
last_audio_duration_ms
last_audio_provider
latest_error
```

如果 `last_audio_provider=gpt-sovits`，说明已经走训练后的 TTS 接口。如果是 `windows-sapi` 或 `silence-fallback`，说明 GPT-SoVITS 没接上或报错。

### 3. 验证 EchoMimic

播报后观察：

```text
avatar_command_state=sent
avatar_job_state=accepted/running-echomimic/ready
avatar_job_status_url=http://127.0.0.1:9002/api/jobs/...
```

打开：

```text
http://127.0.0.1:9002/api/status
http://127.0.0.1:9002/avatar
```

如果 job ready 但画面没变，重点查 `output/echomimic_avatar/latest.mp4` 和浏览器缓存。

### 4. 验证 F2

控制台“弹幕”页填写 live_id，启动抓取。

观察 `/api/status`：

```text
danmaku_provider=f2
comment_connection_state=f2-connected
recent_comments=[...]
```

常见状态：

- `f2-missing-live-id`：没有 live_id。
- `f2-configured`：已配置但未启动。
- `f2-connecting`：连接中。
- `f2-connected`：已连接。
- `f2-not-live`：直播间当前未开播。
- `f2-error`：F2、网络、cookie 或平台侧异常。

### 5. 验证完整脚本任务

控制台“播报”页：

1. 点击“生成当前商品脚本”。
2. 点击“启动任务”。
3. 点击“播下一段”。
4. 等 EchoMimic job ready 后再播下一段。

如果启用自动 worker：

```env
LIVE_TASK_AUTO_ENABLED=true
LIVE_TASK_TICK_SECONDS=20
```

然后用 `run_247.py` 启动，worker 会自动调用 `/api/live/start` 和 `/api/live/tick`。

## TTS 训练完成后的接入要求

最省事的方式：让训练后的 TTS 服务提供 GPT-SoVITS 兼容 `/tts` 接口。当前 `tts_adapter.py` 已经按这个格式请求：

```json
{
  "text": "要合成的文本",
  "text_lang": "zh",
  "ref_audio_path": "D:\\tts\\ref.wav",
  "prompt_lang": "zh",
  "prompt_text": "参考音频文本",
  "text_split_method": "cut5",
  "batch_size": 1,
  "media_type": "wav",
  "streaming_mode": 0
}
```

返回体直接是 WAV 二进制。

如果你的 TTS 服务不是 GPT-SoVITS 协议，只改 `app/tts_adapter.py`，不要改主控和 EchoMimic：

```text
LiveRuntime.speak()
  -> synthesize_text()
  -> TTSResult(path, duration_ms, provider)
```

保持这个函数契约不变，后面整条链路不用动。

## 弹幕自动回答的最小实现方案

新增一个函数即可先跑通：

```python
def build_comment_reply(comment_text: str, active_deal: Deal) -> str:
    intent = classify_comment(comment_text)
    if intent.action == "answer_price":
        return f"这张券现在是 {active_deal.price}，原价 {active_deal.original_price}。"
    if intent.action == "answer_location":
        return f"门店在 {active_deal.address}，商圈是 {active_deal.business_area}。"
    if intent.action == "answer_valid_time":
        return f"有效期是 {active_deal.valid_time}。"
    if intent.action == "answer_refund":
        return active_deal.refund_policy
    return ""
```

然后在后端加一个接口：

```text
POST /api/comments/reply
{
  "author": "观众昵称",
  "text": "多少钱"
}
```

处理逻辑：

```text
add_comment()
  -> classify_comment()
  -> build_comment_reply()
  -> 如果 reply 非空且未限流
  -> runtime.speak(reply)
```

上线前必须加：

- 限流：至少 10 秒一条。
- 队列：EchoMimic job 未完成时不插入新回答。
- 过滤：敏感词、竞品词、辱骂、手机号、地址隐私。
- 人工接管：控制台一键关闭自动回答。

## OBS 串联

OBS 浏览器源加载：

```text
http://127.0.0.1:8765/obs/program
```

`/obs/program` 内部会嵌入当前 `avatar_source_url`，也就是：

```text
http://127.0.0.1:9002/avatar
```

如果只想调数字人画面，可单独加载：

```text
http://127.0.0.1:8765/obs/avatar
```

## 排错优先级

1. `/api/status` 看主控状态。
2. `last_audio_provider` 判断 TTS 是否走对。
3. `last_audio_path` 检查 WAV 是否真实存在且能播放。
4. `avatar_command_state` 判断主控是否成功调用 EchoMimic。
5. `avatar_job_state` 判断 EchoMimic 是否生成成功。
6. `comment_connection_state` 判断 F2 是否连接成功。
7. `logs/live_events.jsonl` 查事件日志。

常见问题：

| 问题 | 原因 | 修复 |
| --- | --- | --- |
| TTS 一直是 `windows-sapi` | 没设置 `TTS_PROVIDER=gpt-sovits` 或 TTS API 不通 | 检查 `.env` 和 `GPT_SOVITS_API_URL` |
| TTS 是 `silence-fallback` | GPT-SoVITS 和 SAPI 都失败 | 看 `latest_error`，单独跑 `self_check_tts.py` |
| EchoMimic job failed | 模型路径、source image、Python runtime 或显存问题 | 打开 `http://127.0.0.1:9002/api/status` |
| F2 not live | 直播间未开播或 live_id 不对 | 确认抖音直播间状态和 live_id |
| OBS 没画面 | OBS 源地址不对或 avatar iframe 没配置 | 先浏览器打开 `/obs/program` 和 `/avatar` |
| 播报重叠 | worker tick 太快或 EchoMimic 生成慢 | 调大 `LIVE_TASK_TICK_SECONDS`，保持 job ready 后再播 |

## 推荐落地顺序

1. 先用 Windows SAPI 跑通主控 -> EchoMimic -> OBS。
2. TTS 训练完成后，把 TTS 服务挂成 GPT-SoVITS 兼容 `/tts`，验证 `last_audio_provider=gpt-sovits`。
3. 接 F2，只看弹幕进入控制台，不自动播。
4. 做半自动弹幕回答：运营点选弹幕 -> 生成回答 -> 播报。
5. 做自动弹幕回答：白名单意图 + 限流 + EchoMimic job 队列保护。
6. 稳定后再接 RTMP/抖音直播伴侣正式开播。
