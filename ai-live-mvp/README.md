# AI Live MVP

## DeepSeek V4 配置

项目已支持 DeepSeek OpenAI-compatible API。默认读取 `ai-live-mvp/.env`，你只需要填写：

```env
DEEPSEEK_API_KEY=你的 DeepSeek API Key
```

默认模型是 `deepseek-v4-flash`，适合直播实时问答。需要更高质量时改成：

```env
LLM_MODEL=deepseek-v4-pro
```

自检：

```bash
py scripts/self_check_llm.py
```

没有填写 API Key 时，系统会自动回退到本地模板话术，不影响 demo 启动。

本项目是“美食团购券 AI 数字人直播”的阶段1骨架。

当前版本不下载模型、不依赖云服务，先跑通：

- 团购券 CSV 加载
- 模板话术生成
- 占位 TTS 音频生成
- 占位数字人片段生成
- 商品预热
- 当前句结束后切换商品
- OBS 状态文件和商品卡片 HTML 输出

## 运行

```bash
python3 scripts/run_demo.py
```

初始化 SQLite 运行库：

```bash
py scripts/init_database.py --db output/live.db --csv data/deals.csv
```

实时本地控制台：

```bash
python3 scripts/run_realtime.py
```

默认地址：

```text
控制台：http://127.0.0.1:8765/console
OBS整合输出：http://127.0.0.1:8765/obs/program
OBS数字人：http://127.0.0.1:8765/obs/avatar
OBS商品卡片：http://127.0.0.1:8765/obs/card
OBS状态页：http://127.0.0.1:8765/obs/status
```

### 24x7 守护运行

先复制 `.env.example` 为 `.env`，填写大模型、数字人、RTMP 和管理令牌配置。

```env
LIVE_HOST=127.0.0.1
LIVE_PORT=8765
LIVE_DB_PATH=output/live.db
ADMIN_TOKEN=换成一串足够长的随机值
AVATAR_MODE=mock
RTMP_ENABLED=false
```

可选开启自动直播任务 worker：

```env
LIVE_TASK_AUTO_ENABLED=true
LIVE_TASK_TICK_SECONDS=20
LIVE_TASK_DEAL_ID=
```

开启后，24x7 守护会额外拉起 `live-task-worker`。它会在主控服务可用后调用 `/api/live/start`，再调用 `/api/live/tick` 播放下一段脚本；主控会根据本段 TTS 音频时长返回 `live_task_next_tick_at`，worker 优先等到这个时间再播下一段。当前商品脚本播完后会自动切到下一个启用商品并继续装载脚本。真实商用前仍需要结合数字人推理耗时和平台画面延迟继续调缓冲，避免话术重叠。

使用 `--db-path` 或 `LIVE_DB_PATH` 运行主控时，直播任务状态会写入 SQLite；主控进程重启后会恢复正在运行的商品、剩余脚本队列、上一段脚本和下一次 tick 时间。

只打印启动计划，不真正拉起服务：

```bash
py scripts/run_247.py --env .env --print-plan
```

拉起 24x7 守护进程：

```bash
py scripts/run_247.py --env .env
```

如果设置了 `ADMIN_TOKEN`，控制台用带令牌的地址打开：

```text
http://127.0.0.1:8765/console?token=你的ADMIN_TOKEN
```

控制台会把令牌保存到浏览器 `localStorage`，后续 API 请求自动携带 `X-Admin-Token`。OBS 页面不加鉴权，便于 OBS 浏览器源读取。

安全要求：

- 商业运行前必须设置 `ADMIN_TOKEN`。
- 未加反向代理、登录系统和 HTTPS 前，不要把 `LIVE_HOST` 绑定到公网地址。
- `LIVE_HOST=0.0.0.0` 只适合可信局域网或反向代理后面。
- `.env` 内含 API Key 和推流密钥，已被 `.gitignore` 排除，不要提交。

交互控制台：

```bash
python3 -m app.console
```

常用命令：

```text
list
preload D001
switch D001
play
ask 周末能不能用？
status
quit
```

## OBS 对接

第一版会输出：

```text
output/playlist/current_state.json
output/playlist/current_card.html
```

OBS 可以先用浏览器源加载 `current_card.html`，验证商品卡片和切换逻辑。

实时版本可在 OBS 中添加浏览器源：

```text
http://127.0.0.1:8765/obs/program
```

如果只想单独接数字人画面，使用：

```text
http://127.0.0.1:8765/obs/avatar
```

在控制台的“数字人”菜单里填入真实数字人服务地址，例如：

```text
http://127.0.0.1:9000/avatar
```

本地联调可以先启动内置 Mock 数字人服务：

```bash
python3 scripts/run_mock_avatar_service.py
```

它会提供：

```text
数字人画面：http://127.0.0.1:9000/avatar
健康检查：http://127.0.0.1:9000/api/health
播报接口：http://127.0.0.1:9000/api/speak
```

主控服务在调用 `/api/speak` 时，会把当前播报文本和商品信息转发给数字人服务的 `/api/speak`。后续接 MuseTalk、LivePortrait、Wav2Lip 或 SaaS 时，只要提供同样的接口和一个可被 OBS iframe 加载的 `/avatar` 页面即可。

#### Avatar speak payload

主控调用数字人服务 `POST /api/speak` 时，请求体包含：

```json
{
  "text": "本次要播报的口播文本",
  "audio_path": "output/audio/realtime/D001_1780000000000.wav",
  "audio_duration_ms": 3200,
  "audio_provider": "windows-sapi",
  "deal_id": "D001",
  "deal": {
    "merchant_name": "示例商家",
    "title": "示例团购券",
    "price": 39.9,
    "highlights": ["卖点1", "卖点2"]
  }
}
```

真实数字人服务应优先使用 `audio_path` 里的 WAV 做口型、表情和动作驱动；如果没有该字段，再按 `text` 自行合成语音。内置 Mock 服务和 MuseTalk 桥接服务已经兼容这个协议。

### MuseTalk 数字人服务

如果本机已有 MuseTalk，可以直接启动 MuseTalk 桥接服务：

```bash
python3 scripts/run_musetalk_avatar_service.py
```

默认行为：

- 自动查找 `~/Downloads/MuseTalk-main.zip` 或 `ai-live-mvp/.runtime/MuseTalk-main`。
- 如果只找到 zip，会解压到 `ai-live-mvp/.runtime/MuseTalk-main`。
- 默认数字人页面是 `http://127.0.0.1:9001/avatar`。
- 默认播报接口是 `http://127.0.0.1:9001/api/speak`。
- 默认使用 MuseTalk 自带演示视频 `data/video/yongen.mp4`。

启动主控后，在控制台“数字人”里填入：

```text
http://127.0.0.1:9001/avatar
```

然后在“播报”里输入文本，主控会调用 MuseTalk 服务，MuseTalk 服务会：

```text
主控传入 WAV audio_path -> MuseTalk 推理 -> latest.mp4 -> /avatar 播放
```

如果你已经有解压好的 MuseTalk 目录或单独的 Conda 环境，显式指定：

```bash
python3 scripts/run_musetalk_avatar_service.py ^
  --musetalk-dir C:\path\to\MuseTalk-main ^
  --python-executable C:\path\to\conda\envs\MuseTalk\python.exe ^
  --source-video C:\path\to\authorized_avatar.mp4 ^
  --port 9001
```

MuseTalk 必须先准备好模型权重。健康检查地址：

```text
http://127.0.0.1:9001/api/health
```

如果页面提示 `missing_model_files`，先在 MuseTalk 目录执行官方下载脚本：

```bat
download_weights.bat
```

真实直播前，把 `--source-video` 换成已授权的真人半身视频。不要使用未授权真人形象或声音。

调试时可打开：

```text
http://127.0.0.1:8765/obs/status
```

## 抖音推流

当前工程能生成 FFmpeg 推流命令，但真实抖音实播必须用抖音直播伴侣或平台后台拿到 RTMP 地址和串流密钥后现场联调。

`.env` 示例：

```env
RTMP_ENABLED=true
RTMP_BASE_URL=rtmp://你的抖音推流地址/live
RTMP_STREAM_KEY=你的串流密钥
RTMP_CAPTURE_MODE=gdigrab
RTMP_CAPTURE_TARGET=AI Live Program
RTMP_AUDIO_SOURCE=你的音频设备名
FFMPEG_PATH=ffmpeg
```

建议先用 OBS 合成 `http://127.0.0.1:8765/obs/program`，再用 OBS 虚拟摄像头或窗口采集给 FFmpeg。真实开播前至少做一次内部试播，检查音画同步、兜底画面、数字人授权、商品券面规则和人工接管。

## 自检

```bash
py scripts/self_check_database.py
py scripts/self_check_realtime.py
py scripts/self_check_247.py
py scripts/self_check_llm.py
```

## 后续替换点

- `app/tts.py`：替换成真实 TTS。
- `app/avatar.py`：替换成 Wav2Lip、LivePortrait、MuseTalk 或其他数字人推理服务。
- `app/content.py`：替换成大模型话术生成。
- `app/obs.py`：升级成 obs-websocket 控制 OBS 场景。
- `app/realtime.py`：替换模拟弹幕、占位 TTS/数字人状态为真实抖音弹幕、TTS 和真人风格数字人服务。
## F2 弹幕抓取

本项目已接入 `Johnserf-Seed/f2` 作为抖音直播弹幕抓取适配器。安装依赖：

```bash
py -m pip install -r requirements.txt
```

`.env` 配置：

```env
DANMAKU_PROVIDER=f2
DOUYIN_LIVE_ID=你的抖音直播间live_id
DOUYIN_COOKIE=
DANMAKU_SHOW_MESSAGE=false
```

启动本地控制台：

```bash
py scripts/run_realtime.py --danmaku-provider f2 --douyin-live-id 你的抖音直播间live_id
```

或用 24x7 守护：

```bash
py scripts/run_247.py --env .env
```

控制台打开 `http://127.0.0.1:8765/console`，在“弹幕”页可以配置 F2 live_id、启动抓取、停止抓取。也可以直接调用：

```bash
curl -X POST http://127.0.0.1:8765/api/danmaku/config -H "Content-Type: application/json" -d "{\"live_id\":\"你的live_id\",\"enabled\":true}"
curl -X POST http://127.0.0.1:8765/api/danmaku/start
curl -X POST http://127.0.0.1:8765/api/danmaku/stop
```

新增自检：

```bash
py scripts/self_check_danmaku_f2.py
```

注意：真实抖音直播间连接受平台规则、账号状态、网络和直播间状态影响。`DOUYIN_COOKIE` 可留空，F2 会生成游客 `ttwid`；多个直播间不要复用同一个游客标识。
