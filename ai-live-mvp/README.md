# AI Live MVP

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

调试时可打开：

```text
http://127.0.0.1:8765/obs/status
```

## 自检

```bash
python3 scripts/self_check_realtime.py
```

## 后续替换点

- `app/tts.py`：替换成真实 TTS。
- `app/avatar.py`：替换成 Wav2Lip、LivePortrait、MuseTalk 或其他数字人推理服务。
- `app/content.py`：替换成大模型话术生成。
- `app/obs.py`：升级成 obs-websocket 控制 OBS 场景。
- `app/realtime.py`：替换模拟弹幕、占位 TTS/数字人状态为真实抖音弹幕、TTS 和真人风格数字人服务。
