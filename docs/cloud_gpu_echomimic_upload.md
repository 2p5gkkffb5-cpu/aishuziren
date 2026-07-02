# Cloud GPU Upload Guide

## Recommended Instance

- GPU: 1 x RTX PRO 6000 96GB is enough for this project and EchoMimicV3 testing.
- CPU / memory: the screenshot default, 22 CPU cores and 110GB RAM, is enough.
- System disk: 30GB is tight but workable for the project only.
- Data disk: expand to at least 150GB. Use 200GB if EchoMimicV3, model weights, generated videos, and logs all stay on the same disk.
- Image: choose a PyTorch / CUDA base image if available. Avoid a plain OS image unless you are ready to install CUDA, PyTorch, ffmpeg, and model dependencies manually.

The project package does not include EchoMimicV3 source or model weights. Put those on the data disk.

## Upload Layout

Recommended cloud paths:

```text
/workspace/aishuziren/ai-live-mvp
/data/echomimic_v3/echomimic_v3
/data/echomimic_v3/models
```

The EchoMimicV3 model folder must contain at least:

```text
/data/echomimic_v3/models/Wan2.1-Fun-1.3B-InP
/data/echomimic_v3/models/wav2vec2-base-960h
/data/echomimic_v3/models/transformer-mmgp.safetensors
```

## First Boot

```bash
cd /workspace
unzip aishuziren-cloud-gpu.zip
cd aishuziren/ai-live-mvp

cp .env.cloud.example .env
python3 -m pip install -r requirements.txt
sudo apt-get update
sudo apt-get install -y ffmpeg
```

Edit `.env`:

```env
DEEPSEEK_API_KEY=your-key
ADMIN_TOKEN=your-long-random-token
ECHOMIMIC_V3_DIR=/data/echomimic_v3/echomimic_v3
ECHOMIMIC_V3_MODELS_DIR=/data/echomimic_v3/models
ECHOMIMIC_V3_PYTHON=/data/echomimic_v3/echomimic_v3/.glut/python
```

If EchoMimicV3 uses a conda environment instead of `.glut/python`, set `ECHOMIMIC_V3_PYTHON` to that environment's Python.

## Smoke Test

```bash
cd /workspace/aishuziren/ai-live-mvp
python3 scripts/run_247.py --env .env --print-plan
python3 scripts/run_echomimic_avatar_service.py --host 127.0.0.1 --port 9002
```

Open:

```text
http://<cloud-ip>:9002/avatar
```

If the health page reports missing paths, fix `.env` first.

## Run Main Console

```bash
cd /workspace/aishuziren/ai-live-mvp
python3 scripts/run_247.py --env .env
```

Open:

```text
http://<cloud-ip>:8765/console?token=<ADMIN_TOKEN>
http://<cloud-ip>:8765/obs/program
```

For public access, put Nginx or the cloud provider's secure tunnel in front of port `8765`. Do not expose the console without `ADMIN_TOKEN`.
