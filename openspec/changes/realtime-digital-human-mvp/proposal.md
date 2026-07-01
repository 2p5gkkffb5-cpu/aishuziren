## Why

现有原型只能生成占位片段和 OBS 商品卡片，不能验证用户真正关心的全实时直播链路。现在需要在 RTX 3060 机器上先跑通“抖音推流、弹幕进入、真人风格数字人状态、商品切换不卡顿”的本地技术闭环，再决定是否采购工作站或专业卡。

## What Changes

- 新增本地 Web 控制台，用于查看直播状态、切换商品、模拟/接入弹幕、人工触发播报和兜底。
- 新增 OBS 浏览器源页面，实时展示当前商品卡片和运行状态。
- 新增实时运行状态模型，记录当前商品、弹幕、播报、数字人、兜底和错误状态。
- 新增弹幕接入能力的本地入口，第一版先支持模拟弹幕，后续替换为抖音弹幕适配器。
- 新增真人风格数字人链路的适配器边界，第一版先做实时状态和占位输出，后续接 MuseTalk/LivePortrait/Wav2Lip。
- 保留现有 CSV 商品库和模板话术，不重写已有 MVP 骨架。

## Capabilities

### New Capabilities

- `local-live-console`: 本地网页控制台，覆盖商品切换、状态查看、弹幕列表、人工播报和兜底控制。
- `obs-live-output`: OBS 浏览器源输出，覆盖商品卡片、状态页和直播画面辅助信息。
- `comment-ingestion`: 弹幕接收入口，覆盖模拟弹幕、过滤、展示和待回答队列。
- `realtime-speaking-pipeline`: 实时说话链路，覆盖文本输入、TTS/数字人适配器边界和运行状态。
- `product-switching`: 商品实时切换，覆盖当前商品上下文更新和不卡顿切换约束。

### Modified Capabilities

- None.

## Impact

- Affected code: `ai-live-mvp/app/*`, `ai-live-mvp/scripts/*`, `ai-live-mvp/README.md`.
- APIs: 新增本地 HTTP API 和 OBS 页面。
- Dependencies: 第一批实现继续使用 Python 标准库，避免新增运行依赖。
- Systems: 后续接入 OBS、抖音直播伴侣、抖音弹幕适配器、TTS 服务、数字人模型服务。
