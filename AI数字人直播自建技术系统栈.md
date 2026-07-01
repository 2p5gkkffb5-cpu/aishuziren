# AI 数字人直播自建技术系统栈

调研日期：2026-07-01  
目标：自建一套对标商用数字人直播 SaaS 的“全实时”技术系统，支持抖音/淘宝直播带货、商品讲解、评论问答、人工接管、OBS/直播伴侣推流。

## 1. 目标边界

要做的是一套实时直播系统，不是单个数字人模型。

系统目标：

```text
直播评论/人工输入
  -> 商品知识库检索
  -> 大模型生成回答
  -> 合规过滤
  -> TTS 实时语音
  -> 数字人口型/表情/动作
  -> OBS 合成
  -> 抖音/淘宝直播伴侣开播
```

第一版不要追求“平台级 SaaS”。先做一套单直播间可用系统，跑稳后再扩展多直播间、多账号、后台管理。

## 2. 总体架构

```text
┌──────────────────────────────────────────────┐
│                 直播运营层                    │
│  抖音直播伴侣 / 淘宝直播伴侣 / OBS / 人工盯场  │
└─────────────────────┬────────────────────────┘
                      │
┌─────────────────────▼────────────────────────┐
│                 直播控制台                    │
│  商品切换 / 话术队列 / 人工接管 / 兜底视频     │
└─────────────────────┬────────────────────────┘
                      │
┌─────────────────────▼────────────────────────┐
│                 AI 编排服务                   │
│  意图识别 / 知识库检索 / 大模型 / 过滤 / 队列   │
└───────────────┬──────────────┬───────────────┘
                │              │
┌───────────────▼──────┐ ┌─────▼────────────────┐
│       TTS 服务        │ │   数字人渲染服务       │
│  音色克隆 / 流式语音   │ │  口型 / 表情 / 头动     │
└───────────────┬──────┘ └─────┬────────────────┘
                │              │
┌───────────────▼──────────────▼────────────────┐
│              音视频合成/输出层                 │
│    WebRTC/NDI/虚拟摄像头/窗口源 -> OBS          │
└──────────────────────────────────────────────┘
```

## 3. 硬件配置

### 3.1 MVP 单机版

适合：先跑通一个直播间，全实时但不追求多路并发。

| 硬件 | 建议 |
|---|---|
| GPU | RTX 4090 24GB |
| CPU | Intel i9 / AMD R9 |
| 内存 | 64GB |
| 硬盘 | 2TB NVMe SSD |
| 网络 | 有线上行 50Mbps+ |
| 系统 | Ubuntu 22.04 优先；Windows 11 + WSL2 可用 |
| 显示器 | 双屏 |
| 备用 | 一段本地兜底讲品视频 |

### 3.2 稳定商用版

适合：每天长时间直播，要求更稳。

| 硬件 | 建议 |
|---|---|
| GPU | 双 RTX 4090，或 RTX 6000 Ada 48GB |
| CPU | i9 / Threadripper / R9 |
| 内存 | 128GB |
| 硬盘 | 4TB NVMe SSD |
| 网络 | 双线路，主宽带 + 5G/备用宽带 |
| 直播机 | 单独一台 Windows 直播电脑跑 OBS/直播伴侣 |
| 推理机 | 一台 Linux GPU 工作站跑 AI 服务 |

推荐分工：

```text
推理机：LLM + TTS + 数字人渲染
直播机：OBS + 抖音直播伴侣 + 人工接管
```

### 3.3 多直播间版

适合：矩阵号、多品牌、多店铺。

| 组件 | 建议 |
|---|---|
| GPU 服务器 | 每 1-2 个直播间至少 1 张 4090 级别 GPU |
| 调度 | Docker Compose 起步；后续 Kubernetes |
| 存储 | NAS + 对象存储 |
| 数据库 | PostgreSQL + Redis |
| 监控 | Prometheus + Grafana |

## 4. 基础软件栈

| 层级 | 推荐 | 作用 |
|---|---|---|
| 系统 | Ubuntu 22.04 LTS | AI 推理环境最省事 |
| GPU 驱动 | NVIDIA Driver + CUDA 12.x | 深度学习推理 |
| 容器 | Docker + NVIDIA Container Toolkit | 隔离模型环境 |
| Python | Python 3.10/3.11 | AI 服务主语言 |
| 后端 | FastAPI | 控制台 API、编排服务 |
| 前端 | Next.js / Vue 3 | 直播控制台 |
| 数据库 | PostgreSQL | 商品、脚本、直播记录 |
| 缓存/队列 | Redis | 问答队列、状态、锁 |
| 向量库 | Qdrant / Milvus / pgvector | 商品知识库检索 |
| 消息总线 | Redis Streams / NATS | 各模块事件通信 |
| 音视频 | FFmpeg / GStreamer | 音视频处理 |
| 推流/合成 | OBS | 最终画面编排 |
| 日志 | Loki / 文件日志起步 | 排查卡顿、答错、崩溃 |
| 监控 | Prometheus + Grafana | GPU、延迟、队列监控 |

MVP 阶段更懒一点：

```text
FastAPI + SQLite/PostgreSQL + Redis + OBS
```

不要第一天就上 Kubernetes。单机 Docker Compose 足够。

## 5. 大模型技术栈

### 5.1 模型选择

| 用途 | 推荐模型 | 说明 |
|---|---|---|
| 商品问答主模型 | Qwen3/Qwen2.5 14B 或 32B Instruct | 中文电商口径好，易本地部署 |
| 低延迟回答 | Qwen 7B/14B 量化 | 用于常见问题、短回答 |
| 复杂话术生成 | Qwen 32B / DeepSeek R1 Distill 32B | 用于脚本生成，不一定直播实时跑 |
| 审核/分类 | Qwen 1.5B/3B/7B 或规则模型 | 判断违规、售后、价格、医疗功效 |
| 备用云模型 | 通义千问 API / DeepSeek API / OpenAI API | 本地模型崩溃时兜底 |

第一版推荐：

```text
实时回答：Qwen 14B 量化
脚本生成：Qwen 32B 或云 API
审核过滤：规则 + 小模型
```

### 5.2 推理框架

| 框架 | 适合 | 说明 |
|---|---|---|
| vLLM | 正式服务 | 高吞吐、流式输出、OpenAI 兼容 API、多模型支持 |
| Ollama | 本地调试 | 快速拉模型、跑 demo，生产可用但不如 vLLM 好管 |
| llama.cpp | 极限轻量 | GGUF 量化、本地 CPU/GPU 混跑 |
| SGLang | 复杂 Agent/结构化生成 | 后期可选 |

推荐：

```text
开发调试：Ollama
正式部署：vLLM OpenAI-compatible server
```

参考：

- vLLM：高吞吐 LLM 推理服务，支持流式输出、OpenAI 兼容 API、多种量化和 Qwen/DeepSeek 等模型：https://github.com/vllm-project/vllm
- Ollama：本地模型运行和管理工具：https://github.com/ollama/ollama
- Qwen3：https://github.com/QwenLM/Qwen3
- DeepSeek-V3：https://github.com/deepseek-ai/DeepSeek-V3

## 6. 商品知识库/RAG

### 6.1 数据内容

每个 SKU 至少要有：

| 字段 | 示例 |
|---|---|
| 商品 ID | sku_001 |
| 商品名 | 某某洗发水 |
| 类目 | 日化 |
| 价格 | 59 元 |
| 规格 | 500ml |
| 核心卖点 | 控油、蓬松、香味 |
| 适用人群 | 油性发质 |
| 不适用人群 | 头皮破损者慎用 |
| 优惠 | 第二件半价 |
| 库存 | 实时/手动更新 |
| 售后 | 7 天无理由 |
| 禁说 | 治疗脱发、永久生发 |
| 标准问答 | Q/A |

### 6.2 技术栈

| 模块 | 推荐 |
|---|---|
| 原始数据 | CSV/Excel 起步 |
| 数据库 | PostgreSQL |
| 向量化 | bge-m3 / bge-large-zh / Qwen embedding |
| 向量库 | pgvector 起步；Qdrant 更独立 |
| 检索策略 | 关键词 + 向量混合检索 |
| 召回后处理 | rerank + 规则优先 |

规则优先级：

```text
禁用词/风控规则 > 当前商品事实 > 售后政策 > 大模型自由发挥
```

直播回答不能让大模型自由编价格、库存、功效。

## 7. TTS/声音克隆技术栈

### 7.1 推荐模型

| 模型 | 用途 | 说明 |
|---|---|---|
| CosyVoice / Fun-CosyVoice | 中文、多语言、声音克隆、流式 TTS | 推荐优先试 |
| Fish Speech | 开源 TTS、声音克隆、流式能力 | 可作为替代 |
| GPT-SoVITS | 中文社区成熟，克隆效果可调 | 调参成本更高 |
| F5-TTS | 轻量克隆 | 可作为实验备选 |

推荐：

```text
第一版：CosyVoice
备用：Fish Speech
特殊音色实验：GPT-SoVITS
```

参考：

- CosyVoice：支持多语言、声音克隆、流式能力，官方 README 提到双向流式和低延迟：https://github.com/FunAudioLLM/CosyVoice
- Fish Speech：https://github.com/fishaudio/fish-speech

### 7.2 声音数据要求

| 类型 | 要求 |
|---|---|
| 授权 | 必须有本人书面授权 |
| 采样 | 16k/24k/48k WAV 均可，统一处理 |
| 时长 | 最少 1-3 分钟可试；稳定建议 10-30 分钟干净音频 |
| 内容 | 普通话、商品口播、常见语气 |
| 环境 | 无混响、无背景音乐、无多人声 |

## 8. 数字人/口型/表情技术栈

### 8.1 推荐模型

| 模型 | 适合 | 说明 |
|---|---|---|
| MuseTalk | 实时口型同步 | 适合直播数字人口型，论文称 256x256 口型区域 30 FPS |
| LivePortrait | 头像/半身动画、表情/头动 | 速度快，论文称 RTX 4090 上 12.8ms 级生成 |
| Wav2Lip | 稳定老牌口型同步 | 质量不一定最新，但工程资料多 |
| EchoMimicV2 | 半身动作更丰富 | 成本更高，后期增强 |
| LatentSync | 口型质量方向 | 可实验，不作为第一版主链路 |

推荐：

```text
第一版：MuseTalk 或 LivePortrait
兜底：Wav2Lip
后期：EchoMimicV2 做半身动作
```

参考：

- MuseTalk：https://arxiv.org/abs/2410.10122
- LivePortrait：https://arxiv.org/abs/2407.03168

### 8.2 形象素材要求

| 素材 | 要求 |
|---|---|
| 真人授权视频 | 正面、光线均匀、无遮挡 |
| 口播视频 | 3-5 分钟起步，推荐 10 分钟 |
| 表情素材 | 微笑、自然、认真、惊喜 |
| 服装 | 和直播商品类目匹配 |
| 背景 | 纯色/绿幕更好 |
| 禁止 | 未授权真人、明星脸、他人主播形象 |

## 9. ASR/评论输入

如果只是读直播评论，不一定需要 ASR。ASR 用于真人语音接管、运营口头指令、直播回放分析。

| 用途 | 推荐 |
|---|---|
| 语音转文字 | FunASR / Whisper |
| 评论输入 | 官方后台/人工复制/合规接口 |
| 运营指令 | 本地 ASR + 热词 |
| 回放复盘 | Whisper / FunASR 批处理 |

参考：

- FunASR：工业级语音识别工具，README 提到流式、多语言、说话人等能力：https://github.com/modelscope/FunASR
- Whisper：https://github.com/openai/whisper

抖音评论抓取要谨慎。不要使用明显绕过平台风控、模拟登录、批量爬取的工具作为核心链路。第一版可人工复制高频问题，或用直播后台可见评论人工触发。

## 10. 音视频合成与推流

### 10.1 推荐链路

```text
数字人渲染窗口 / Web 页面
  -> OBS 窗口采集
  -> 商品图/背景/字幕/挂件
  -> OBS 虚拟摄像头
  -> 抖音直播伴侣
```

MVP 用窗口采集最省事。等稳定后再上 NDI/WebRTC。

### 10.2 技术选型

| 模块 | 推荐 |
|---|---|
| 合成 | OBS |
| 音视频处理 | FFmpeg |
| 实时管道 | WebRTC / NDI / GStreamer |
| 字幕 | OBS Browser Source / WebSocket |
| 商品展示 | 前端 Web 页面 + OBS Browser Source |
| 兜底 | 本地循环视频源 |

参考：

- OBS 官方支持实时音视频采集、混流、直播推流和多来源场景：https://obsproject.com/

## 11. 直播控制台

第一版控制台必须有这些功能：

| 功能 | 说明 |
|---|---|
| 当前商品 | 显示正在讲的 SKU |
| 商品切换 | 手动切换商品 |
| 话术队列 | 待播报内容列表 |
| AI 回答预览 | 播出前给运营看 |
| 一键播报 | 人工确认后播 |
| 一键暂停 | 停止 AI 输出 |
| 人工接管 | 切到真人麦/兜底视频 |
| 禁用词提醒 | 红色高亮 |
| 日志 | 每次回答、耗时、来源 |
| 状态监控 | LLM/TTS/数字人/OBS 是否正常 |

技术：

```text
前端：Next.js 或 Vue 3
后端：FastAPI
通信：WebSocket
状态：Redis
数据库：PostgreSQL
```

## 12. 合规与风控模块

### 12.1 必须做

| 风控点 | 做法 |
|---|---|
| AI 身份标识 | 直播间说明“AI 数字人/虚拟主播” |
| 肖像/声音授权 | 签授权协议，留存素材来源 |
| 禁用词 | 类目禁词 + 平台禁词 + 自定义禁词 |
| 功效夸大 | 医疗、保健、美妆功效强规则限制 |
| 价格库存 | 只能读数据库，不让模型编 |
| 人工接管 | 必须一键切换 |
| 违法内容 | 停止生成、记录、人工处理 |

### 12.2 技术实现

```text
用户问题
  -> 输入过滤
  -> 检索商品事实
  -> LLM 生成
  -> 输出过滤
  -> 规则改写/拒答
  -> 人工确认/自动播报
```

不要只靠大模型自觉合规。规则必须在模型前后各做一次。

法规参考：

- 《生成式人工智能服务管理暂行办法》：https://www.cac.gov.cn/2023-07/13/c_1690898327029107.htm

## 13. 数据库设计

MVP 表：

| 表 | 用途 |
|---|---|
| products | 商品基础信息 |
| product_faqs | 商品问答 |
| forbidden_terms | 禁用词 |
| live_sessions | 直播场次 |
| live_events | 评论、切商品、接管等事件 |
| speech_queue | 播报队列 |
| ai_responses | AI 回答记录 |
| assets | 数字人素材、音频、视频 |
| operators | 运营账号 |

后期再加：

| 表 | 用途 |
|---|---|
| model_configs | 模型配置 |
| prompt_templates | 提示词模板 |
| audit_logs | 审计日志 |
| metrics | 延迟、错误、转化 |
| shops | 多店铺 |
| channels | 多平台 |

## 14. 服务拆分

MVP 可以一个后端服务，内部模块化。稳定后拆服务。

| 服务 | 职责 |
|---|---|
| control-api | 控制台 API |
| orchestrator | AI 编排、状态机 |
| rag-service | 商品知识库检索 |
| llm-service | 大模型推理 |
| tts-service | 语音合成 |
| avatar-service | 数字人渲染 |
| media-service | 音视频输出 |
| audit-service | 合规过滤 |
| monitor-service | 健康检查、延迟监控 |

最小部署：

```text
app-api + redis + postgres + llm + tts + avatar
```

## 15. 部署拓扑

### 15.1 单机 MVP

```text
RTX 4090 工作站
  - Docker
  - FastAPI
  - Redis
  - PostgreSQL
  - vLLM/Ollama
  - CosyVoice
  - MuseTalk/LivePortrait
  - OBS
  - 抖音直播伴侣
```

优点：便宜、快。  
缺点：模型崩了可能影响直播。

### 15.2 双机稳定版

```text
Linux 推理机
  - LLM
  - TTS
  - Avatar
  - RAG

Windows 直播机
  - OBS
  - 抖音直播伴侣
  - 运营控制台
```

优点：直播更稳。  
缺点：多一台机器和局域网调试。

### 15.3 多机商业版

```text
GPU 推理池
  -> LLM/TTS/Avatar

业务服务
  -> API/RAG/Audit/Queue

直播工作站
  -> OBS/直播伴侣

监控
  -> Prometheus/Grafana/Loki
```

## 16. 延迟预算

| 环节 | 目标 |
|---|---|
| 评论进入 | 0.2-1 秒 |
| 检索 | 0.1-0.5 秒 |
| LLM 首 token | 0.5-2 秒 |
| TTS 首包 | 0.2-1 秒 |
| 数字人口型 | 0.5-2 秒 |
| OBS/平台延迟 | 3-8 秒 |

总观众体感：5-12 秒。

优化顺序：

1. 常见问题走缓存，不走大模型。
2. LLM 流式输出，边生成边送 TTS。
3. TTS 流式输出，边合成边驱动口型。
4. 数字人提前保持 idle 动作，不要每次冷启动。
5. 复杂问题进入人工确认，不抢实时。

## 17. 开发里程碑

### Phase 1：本地口播闭环

目标：输入文字，数字人开口说话，OBS 能采集。

技术：

- CosyVoice/Fish Speech
- MuseTalk/LivePortrait
- OBS 窗口采集

验收：

- 30 秒文本可生成语音和口型。
- 音画同步可接受。
- 连续 10 分钟不崩。

### Phase 2：商品知识库

目标：围绕商品回答，不胡编。

技术：

- PostgreSQL
- pgvector/Qdrant
- bge/Qwen embedding
- FastAPI

验收：

- 20 个商品 FAQ 能正确回答。
- 价格、库存、售后从数据库读取。
- 禁用词能拦截。

### Phase 3：直播控制台

目标：运营能控制 AI。

技术：

- Next.js/Vue
- FastAPI
- WebSocket
- Redis

验收：

- 能切商品。
- 能预览回答。
- 能一键播报/暂停/接管。

### Phase 4：半实时互动

目标：评论问题进入队列，运营确认后播报。

技术：

- 评论采集/人工输入
- 问答队列
- TTS 流式
- 数字人实时口型

验收：

- 从提问到播报 10 秒内。
- 运营能拒绝不合规回答。
- 连续 1 小时稳定。

### Phase 5：全实时增强

目标：常见问题自动播报，复杂问题人工确认。

技术：

- 缓存 FAQ
- 风控规则
- 小模型分类
- 监控报警

验收：

- 常见问题 5-8 秒响应。
- 连续 2 小时稳定。
- 有兜底视频和恢复机制。

## 18. 人员配置

最小团队：

| 角色 | 人数 | 职责 |
|---|---:|---|
| 全栈/后端工程 | 1 | API、队列、控制台、数据 |
| AI 工程 | 1 | LLM、TTS、数字人模型部署 |
| 直播运营 | 1 | 商品、话术、盯场、复盘 |

更稳团队：

| 角色 | 人数 |
|---|---:|
| 后端工程 | 1 |
| 前端工程 | 1 |
| AI/音视频工程 | 1-2 |
| 运维/部署 | 0.5 |
| 直播运营 | 1-2 |

## 19. 成本估算

### MVP

| 项目 | 估算 |
|---|---:|
| RTX 4090 工作站 | 2-4 万 RMB |
| 备用直播电脑 | 0.5-1 万 RMB |
| 麦克风/灯光/采集 | 0.2-0.5 万 RMB |
| 开发周期 | 4-8 周 |

### 稳定版

| 项目 | 估算 |
|---|---:|
| 双 4090 推理机 | 5-8 万 RMB |
| Windows 直播机 | 0.8-1.5 万 RMB |
| NAS/备份/网络 | 0.5-1 万 RMB |
| 开发周期 | 2-3 个月 |

## 20. 技术选型最终建议

第一版直接选：

```text
系统：Ubuntu 22.04 + Docker
后端：FastAPI
前端：Next.js
数据库：PostgreSQL + pgvector
缓存：Redis
LLM：Qwen 14B/32B + vLLM
调试：Ollama
TTS：CosyVoice
数字人：MuseTalk 或 LivePortrait
音视频：OBS + FFmpeg
开播：抖音直播伴侣
监控：Prometheus + Grafana，早期可先日志
```

暂时不选：

- Kubernetes：等多直播间再上。
- 自训大模型：成本太高。
- 自研推流协议：OBS 已经够用。
- 全自动评论抓取：平台风险高。
- 3D 全身数字人：带货第一版不需要。

## 21. 风险清单

| 风险 | 解决 |
|---|---|
| 嘴型不同步 | 固定模型版本，做音频缓冲校准 |
| 回答乱编 | 商品事实强约束 + 输出过滤 |
| 延迟过高 | FAQ 缓存 + 流式 LLM/TTS |
| 模型崩溃 | 兜底视频 + 人工接管 |
| 平台违规 | AI 标识 + 禁用词 + 类目规则 |
| 声音侵权 | 只用授权音色 |
| 直播中断 | 推理机和直播机分离 |
| 成本失控 | 先单直播间，不做平台化 |

## 22. 最短可执行方案

如果马上开工，按这个顺序：

```text
1. 买 RTX 4090 工作站
2. 装 Ubuntu 22.04 + CUDA + Docker
3. 跑通 CosyVoice
4. 跑通 MuseTalk 或 LivePortrait
5. 用 OBS 采集数字人窗口
6. 建 CSV 商品知识库
7. FastAPI 做一个输入问题 -> 回答 -> 播报接口
8. 做最小控制台：输入问题、选择商品、点击播报
9. 接抖音直播伴侣试播
10. 加禁用词、兜底视频、人工接管
```

这就是最短的自建全实时路线。

## 23. 资料来源

- vLLM：https://github.com/vllm-project/vllm
- Ollama：https://github.com/ollama/ollama
- Qwen3：https://github.com/QwenLM/Qwen3
- DeepSeek-V3：https://github.com/deepseek-ai/DeepSeek-V3
- CosyVoice：https://github.com/FunAudioLLM/CosyVoice
- Fish Speech：https://github.com/fishaudio/fish-speech
- FunASR：https://github.com/modelscope/FunASR
- Whisper：https://github.com/openai/whisper
- MuseTalk：https://arxiv.org/abs/2410.10122
- LivePortrait：https://arxiv.org/abs/2407.03168
- OBS：https://obsproject.com/
- 生成式人工智能服务管理暂行办法：https://www.cac.gov.cn/2023-07/13/c_1690898327029107.htm
