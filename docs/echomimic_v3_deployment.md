# EchoMimicV3 Deployment

## Paths

The local EchoMimicV3 package is expected here:

```text
D:\BaiduNetdiskDownload\echomimic_v3\echomimic_v3-250812\echomimic_v3
D:\BaiduNetdiskDownload\echomimic_v3\models-250810\models
```

The project keeps these large folders outside git. The bridge service creates a runtime overlay at:

```text
ai-live-mvp\.runtime\echomimic_v3_overlay
```

## Direct Run

```bash
cd ai-live-mvp
py scripts/run_echomimic_avatar_service.py --host 127.0.0.1 --port 9002
```

Open:

```text
http://127.0.0.1:9002/avatar
```

Set the same URL in the realtime console as the avatar service URL.

## 24x7 Run

Set these values in `ai-live-mvp/.env`:

```env
AVATAR_MODE=echomimic
AVATAR_HOST=127.0.0.1
AVATAR_PORT=9002
ECHOMIMIC_V3_DIR=D:\BaiduNetdiskDownload\echomimic_v3\echomimic_v3-250812\echomimic_v3
ECHOMIMIC_V3_MODELS_DIR=D:\BaiduNetdiskDownload\echomimic_v3\models-250810\models
ECHOMIMIC_V3_SOURCE_IMAGE=data\avatars\main_host\4shitu.png
```

Then run:

```bash
cd ai-live-mvp
py scripts/run_247.py --env .env
```

## API

The bridge matches the existing avatar protocol:

```text
GET  /avatar
GET  /api/health
GET  /api/status
POST /api/speak
GET  /api/jobs/{job_id}
```

`POST /api/speak` uses the `audio_path` passed by the main live runtime. If no valid audio file exists, it creates a short silence WAV so the job can still be diagnosed.

## Self Check

```bash
cd ai-live-mvp
py scripts/self_check_echomimic.py
```

The self-check validates path discovery, model folder discovery, the bundled EchoMimic Python runtime, health output, and 24x7 supervisor wiring. It does not run GPU inference.
