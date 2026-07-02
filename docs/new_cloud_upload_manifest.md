# New Cloud Upload Manifest

## Required Uploads

Upload these files with JupyterLab.

### Project package

Local file:

```text
C:\Users\EDY\Documents\Codex\2026-07-01\2p5gkkffb5-cpu-aishuziren-https-github-com\aishuziren\dist\aishuziren-cloud-gpu.zip
```

Cloud target:

```text
/root/autodl-tmp/aishuziren/
```

Size:

```text
2.5 MB
```

### EchoMimic V3 source

Local file:

```text
D:\BaiduNetdiskDownload\echomimic_v3\echomimic_v3-250812.zip
```

Cloud target:

```text
/root/autodl-tmp/echomimic_v3/
```

Size:

```text
4.28 GB
```

### EchoMimic V3 models

Local file:

```text
D:\BaiduNetdiskDownload\echomimic_v3\models-250810.zip
```

Cloud target:

```text
/root/autodl-tmp/echomimic_v3/
```

Size:

```text
14.74 GB
```

## GPT-SoVITS Related

### GPT-SoVITS pretrained package

Local file:

```text
C:\Users\EDY\Documents\Codex\2026-07-01\2p5gkkffb5-cpu-aishuziren-https-github-com\aishuziren\vendor\GPT-SoVITS\GPT_SoVITS\pretrained_models\GPT-SoVITS-v2pro-20250604-nvidia50.7z
```

Cloud target:

```text
/root/autodl-tmp/gpt-sovits/
```

Size:

```text
8.23 GB
```

### Local trained GPT-SoVITS package directory

Local directory:

```text
C:\Users\EDY\Documents\Codex\2026-07-01\2p5gkkffb5-cpu-aishuziren-https-github-com\aishuziren\vendor\GPT-SoVITS-v2pro-package
```

Size:

```text
17.27 GB, 58600 files
```

Do not upload this directory as loose files through JupyterLab. Compress it first or upload only the final voice weights below.

Useful final voice weights:

```text
C:\Users\EDY\Documents\Codex\2026-07-01\2p5gkkffb5-cpu-aishuziren-https-github-com\aishuziren\vendor\GPT-SoVITS-v2pro-package\GPT_weights_v2Pro\default_speaker-e15.ckpt
C:\Users\EDY\Documents\Codex\2026-07-01\2p5gkkffb5-cpu-aishuziren-https-github-com\aishuziren\vendor\GPT-SoVITS-v2pro-package\SoVITS_weights_v2Pro\default_speaker_e8_s264.pth
```

Upload target:

```text
/root/autodl-tmp/gpt-sovits/weights/
```

## Cloud Unpack Commands

If the new upload package includes `ai-live-mvp/scripts/cloud_autodl_deploy.sh`, use the one-command bootstrap below after uploading the three required zip files:

```bash
mkdir -p /root/autodl-tmp/aishuziren
cd /root/autodl-tmp/aishuziren
unzip aishuziren-cloud-gpu.zip
cd ai-live-mvp
bash scripts/cloud_autodl_deploy.sh
```

The script will move zip files found under `/root` into `/root/autodl-tmp`, unpack EchoMimic, write `.env`, install basic dependencies, and run project self-checks.

Manual commands:

```bash
mkdir -p /root/autodl-tmp/aishuziren
mkdir -p /root/autodl-tmp/echomimic_v3
mkdir -p /root/autodl-tmp/gpt-sovits/weights

cd /root/autodl-tmp/aishuziren
unzip aishuziren-cloud-gpu.zip

cd /root/autodl-tmp/echomimic_v3
unzip echomimic_v3-250812.zip
rm echomimic_v3-250812.zip
unzip models-250810.zip
rm models-250810.zip
```

Expected EchoMimic paths after unpack:

```text
/root/autodl-tmp/echomimic_v3/echomimic_v3-250812/echomimic_v3/app.py
/root/autodl-tmp/echomimic_v3/models-250810/models/Wan2.1-Fun-1.3B-InP
/root/autodl-tmp/echomimic_v3/models-250810/models/wav2vec2-base-960h
```

Project `.env` paths:

```env
ECHOMIMIC_V3_DIR=/root/autodl-tmp/echomimic_v3/echomimic_v3-250812/echomimic_v3
ECHOMIMIC_V3_MODELS_DIR=/root/autodl-tmp/echomimic_v3/models-250810/models
ECHOMIMIC_V3_PYTHON=/root/miniconda3/bin/python3
```
