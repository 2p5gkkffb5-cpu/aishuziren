## Context

当前仓库已有 `ai-live-mvp`，实现了 CSV 商品加载、模板话术、占位 TTS、占位数字人文件、播放队列和 OBS 商品卡片文件输出。用户最终确认的目标不是片段队列演示，而是 3060 机器上的真人风格全实时技术验证：能推抖音、能收弹幕、能切商品不卡顿、数字人能正常运行。

约束：

- 本机 GPU 是 RTX 3060，不能同时承担本地 LLM、本地 TTS、真人数字人和 OBS 推流的高负载。
- 第一版应尽量少加依赖，优先让控制链路可跑、可观察、可替换。
- 真实抖音弹幕、TTS、MuseTalk/LivePortrait 需要账号、授权素材、模型和环境，不能在空仓库里假装完成。

## Goals / Non-Goals

**Goals:**

- 提供本地 Web 控制台，能控制和观察实时直播状态。
- 提供 OBS 浏览器源页面，能展示当前商品卡片和调试状态。
- 提供弹幕输入入口，第一版用模拟弹幕验证控制台和队列。
- 提供实时播报入口，第一版记录 speaking/avatar 状态，后续接真实 TTS 和数字人服务。
- 商品切换只更新状态和上下文，不重启数字人服务，不重建 OBS 场景。

**Non-Goals:**

- 不在第一批任务里集成真实抖音弹幕协议。
- 不在第一批任务里下载或运行 MuseTalk/LivePortrait/Wav2Lip。
- 不训练模型。
- 不做桌面软件壳。
- 不做多直播间、多账号、订单系统。

## Decisions

### Decision: 本地 Web App 优先于桌面软件

使用本地 HTTP 服务提供 `/console`、`/obs/card`、`/obs/status` 和 JSON API。OBS 直接加载浏览器源，运营在浏览器里操作。

Alternatives considered:

- 桌面软件：打包、权限、OBS 对接和更新成本更高，第一版不需要。
- 纯 CLI：开发更快，但无法贴近 OBS 浏览器源和运营工作流。

### Decision: 第一批继续使用 Python 标准库

用 `http.server` + 线程锁实现一个本地控制服务。控制台用浏览器轮询状态，不先引入 FastAPI/WebSocket。

Alternatives considered:

- FastAPI + WebSocket：更标准，但会新增依赖和安装步骤。
- Node/Next.js：前端体验更好，但对当前 Python 骨架是额外栈。

### Decision: 真实外部能力先做适配器边界

TTS、数字人、抖音弹幕第一批只暴露调用入口和状态，不假装真实接入。后续替换对应模块即可。

Alternatives considered:

- 直接接 MuseTalk/LivePortrait：需要模型、CUDA、素材、依赖和调参，风险高。
- 继续片段队列：不符合用户“全实时”的核心验证目标。

### Decision: 商品切换只改共享状态

切换商品时更新 `current_deal_id` 和商品卡片数据，不重启 HTTP 服务、OBS 源、数字人服务。

Alternatives considered:

- 切换时重新生成完整片段：容易卡顿，不符合全实时验证目标。
- 切换 OBS 场景：风险更高，第一版只更新浏览器源内容。

## Risks / Trade-offs

- 真实弹幕协议不可用 -> 先用模拟弹幕入口验证系统内部链路，真实接入时只替换 `comment-ingestion` 适配器。
- 3060 数字人帧率不足 -> 降分辨率、降帧率，LLM/TTS 优先走外部服务。
- 标准库 HTTP 不是长期架构 -> 第一版足够验证，稳定后再换 FastAPI/WebSocket。
- 轮询不是严格实时 -> 1 秒级刷新足够 OBS 卡片和控制台验证，后续再升级 WebSocket。

## Migration Plan

1. 在现有 `ai-live-mvp` 中新增本地实时服务，不删除原 `run_demo.py` 和 CLI。
2. 保留 CSV 商品库和模板话术。
3. 新服务通过独立脚本启动，避免影响旧 demo。
4. 验证通过后，再逐步替换 TTS、数字人和弹幕适配器。

## Open Questions

- 真实抖音弹幕采用哪种合规接入方式。
- 第一版 TTS 使用哪个服务或本地引擎。
- 真人素材采用照片驱动还是半身视频驱动。
- 数字人优先试 MuseTalk、LivePortrait 还是 Wav2Lip。
