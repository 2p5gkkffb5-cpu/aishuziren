# SoulX-FlashHead 数字人配置

当前项目已接入 `Soul-AILab/SoulX-FlashHead` 作为数字人 backend，主控仍调用统一协议：

```text
POST http://127.0.0.1:9003/api/speak
GET  http://127.0.0.1:9003/avatar
GET  http://127.0.0.1:9003/api/health
```

## 目录结构

代码仓库已配置到：

```text
ai-live-mvp/.runtime/SoulX-FlashHead
```

权重按官方说明放到：

```text
ai-live-mvp/.runtime/SoulX-FlashHead/models/SoulX-FlashHead-1_3B
ai-live-mvp/.runtime/SoulX-FlashHead/models/wav2vec2-base-960h
```

## 权重下载

在 `ai-live-mvp/.runtime/SoulX-FlashHead` 下执行：

```bash
pip install "huggingface_hub[cli]"
huggingface-cli download Soul-AILab/SoulX-FlashHead-1_3B --local-dir ./models/SoulX-FlashHead-1_3B
huggingface-cli download facebook/wav2vec2-base-960h --local-dir ./models/wav2vec2-base-960h
```

国内网络可先设置：

```bash
set HF_ENDPOINT=https://hf-mirror.com
```

## Python 环境

官方推荐独立环境：

```bash
conda create -n flashhead python=3.10
conda activate flashhead
pip install torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/cu128
pip install -r requirements.txt
pip install ninja
pip install flash_attn==2.8.0.post2 --no-build-isolation
```

如果使用独立环境，把 `.env` 里的 `FLASHHEAD_PYTHON` 指到该环境的 `python.exe`。

## 启动

当前 `.env` 已设置：

```env
AVATAR_MODE=flashhead
AVATAR_PORT=9003
FLASHHEAD_DIR=.runtime\SoulX-FlashHead
FLASHHEAD_CKPT_DIR=.runtime\SoulX-FlashHead\models\SoulX-FlashHead-1_3B
FLASHHEAD_WAV2VEC_DIR=.runtime\SoulX-FlashHead\models\wav2vec2-base-960h
FLASHHEAD_SOURCE_IMAGE=data\avatars\main_host\4shitu.png
FLASHHEAD_MODEL_TYPE=lite
FLASHHEAD_AUDIO_ENCODE_MODE=stream
```

启动计划检查：

```bash
py scripts/run_247.py --env .env --print-plan
```

正式启动：

```bash
py scripts/run_247.py --env .env
```

如果 `/api/health` 返回 `ready=false`，优先看 `missing_required_paths`，通常是权重目录或 `FLASHHEAD_PYTHON` 未配置。
