#!/usr/bin/env bash
set -euo pipefail

DATA_ROOT="${DATA_ROOT:-/root/autodl-tmp}"
PROJECT_ROOT="${PROJECT_ROOT:-$DATA_ROOT/aishuziren}"
PROJECT_ZIP="${PROJECT_ZIP:-aishuziren-cloud-gpu.zip}"
ECHOMIMIC_ROOT="${ECHOMIMIC_ROOT:-$DATA_ROOT/echomimic_v3}"
GPT_SOVITS_ROOT="${GPT_SOVITS_ROOT:-$DATA_ROOT/gpt-sovits}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

log() {
  printf '\n[%s] %s\n' "$(date '+%H:%M:%S')" "$*"
}

find_first() {
  local pattern="$1"
  find /root "$DATA_ROOT" -maxdepth 4 -type f -name "$pattern" 2>/dev/null | head -n 1
}

ensure_command() {
  local command_name="$1"
  if ! command -v "$command_name" >/dev/null 2>&1; then
    return 1
  fi
}

install_system_packages() {
  log "Installing system packages"
  if ensure_command apt-get; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y unzip ffmpeg p7zip-full
  else
    log "apt-get not found; skip system package install"
  fi
}

move_if_needed() {
  local source="$1"
  local target_dir="$2"
  local target="$target_dir/$(basename "$source")"
  mkdir -p "$target_dir"
  if [ "$source" = "$target" ]; then
    return 0
  fi
  log "Moving $(basename "$source") to $target_dir"
  mv "$source" "$target"
}

unzip_once() {
  local zip_path="$1"
  local target_dir="$2"
  local marker="$3"
  if [ -e "$marker" ]; then
    log "Already unpacked: $marker"
    return 0
  fi
  if [ ! -f "$zip_path" ]; then
    log "Missing zip: $zip_path"
    return 1
  fi
  mkdir -p "$target_dir"
  log "Unpacking $(basename "$zip_path")"
  unzip -q "$zip_path" -d "$target_dir"
}

extract_7z_once() {
  local archive_path="$1"
  local target_dir="$2"
  if [ ! -f "$archive_path" ]; then
    return 0
  fi
  mkdir -p "$target_dir"
  log "Extracting $(basename "$archive_path")"
  7z x -y "$archive_path" "-o$target_dir"
}

prepare_project() {
  log "Preparing project"
  mkdir -p "$PROJECT_ROOT"
  local found_zip
  found_zip="$(find_first "$PROJECT_ZIP" || true)"
  if [ -n "$found_zip" ]; then
    move_if_needed "$found_zip" "$PROJECT_ROOT"
  fi
  unzip_once "$PROJECT_ROOT/$PROJECT_ZIP" "$PROJECT_ROOT" "$PROJECT_ROOT/ai-live-mvp/scripts/run_247.py"
}

prepare_echomimic() {
  log "Preparing EchoMimicV3"
  mkdir -p "$ECHOMIMIC_ROOT"
  local source_zip models_zip
  source_zip="$(find_first "echomimic_v3-250812.zip" || true)"
  models_zip="$(find_first "models-250810.zip" || true)"
  if [ -n "$source_zip" ]; then
    move_if_needed "$source_zip" "$ECHOMIMIC_ROOT"
  fi
  if [ -n "$models_zip" ]; then
    move_if_needed "$models_zip" "$ECHOMIMIC_ROOT"
  fi
  unzip_once "$ECHOMIMIC_ROOT/echomimic_v3-250812.zip" "$ECHOMIMIC_ROOT" "$ECHOMIMIC_ROOT/echomimic_v3-250812/echomimic_v3/app.py"
  unzip_once "$ECHOMIMIC_ROOT/models-250810.zip" "$ECHOMIMIC_ROOT" "$ECHOMIMIC_ROOT/models-250810/models/Wan2.1-Fun-1.3B-InP"
}

prepare_gpt_sovits_optional() {
  log "Preparing GPT-SoVITS archives if present"
  mkdir -p "$GPT_SOVITS_ROOT"
  local archive
  archive="$(find_first "GPT-SoVITS-v2pro-20250604-nvidia50.7z" || true)"
  if [ -n "$archive" ]; then
    move_if_needed "$archive" "$GPT_SOVITS_ROOT"
    extract_7z_once "$GPT_SOVITS_ROOT/$(basename "$archive")" "$GPT_SOVITS_ROOT"
  else
    log "No GPT-SoVITS pretrained 7z found; skip"
  fi
}

write_env() {
  local app_dir="$PROJECT_ROOT/ai-live-mvp"
  local env_file="$app_dir/.env"
  log "Writing .env"
  cd "$app_dir"
  if [ ! -f "$env_file" ]; then
    cp .env.cloud.example .env
  fi

  "$PYTHON_BIN" - "$env_file" <<'PY'
from pathlib import Path
import sys

env_path = Path(sys.argv[1])
values = {
    "LIVE_HOST": "0.0.0.0",
    "LIVE_PORT": "8765",
    "ADMIN_TOKEN": "change-me-to-a-long-random-token",
    "TTS_PROVIDER": "gpt-sovits",
    "GPT_SOVITS_API_URL": "http://127.0.0.1:9880",
    "AVATAR_MODE": "echomimic",
    "AVATAR_HOST": "127.0.0.1",
    "AVATAR_PORT": "9002",
    "ECHOMIMIC_V3_DIR": "/root/autodl-tmp/echomimic_v3/echomimic_v3-250812/echomimic_v3",
    "ECHOMIMIC_V3_MODELS_DIR": "/root/autodl-tmp/echomimic_v3/models-250810/models",
    "ECHOMIMIC_V3_PYTHON": "/root/miniconda3/bin/python3",
    "ECHOMIMIC_V3_SOURCE_IMAGE": "data/avatars/main_host/4shitu.png",
}

lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
seen = set()
out = []
for line in lines:
    if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
        out.append(line)
        continue
    key = line.split("=", 1)[0].strip()
    if key in values:
        out.append(f"{key}={values[key]}")
        seen.add(key)
    else:
        out.append(line)
for key, value in values.items():
    if key not in seen:
        out.append(f"{key}={value}")
env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
PY
}

install_python_deps() {
  log "Installing project Python dependencies"
  cd "$PROJECT_ROOT/ai-live-mvp"
  "$PYTHON_BIN" -m pip install -r requirements.txt
}

verify_paths() {
  log "Verifying paths"
  test -f "$PROJECT_ROOT/ai-live-mvp/scripts/run_247.py"
  test -f "$ECHOMIMIC_ROOT/echomimic_v3-250812/echomimic_v3/app.py"
  test -d "$ECHOMIMIC_ROOT/models-250810/models/Wan2.1-Fun-1.3B-InP"
  test -d "$ECHOMIMIC_ROOT/models-250810/models/wav2vec2-base-960h"
  log "Path verification passed"
}

run_self_checks() {
  log "Running project self-checks"
  cd "$PROJECT_ROOT/ai-live-mvp"
  "$PYTHON_BIN" scripts/self_check_database.py
  "$PYTHON_BIN" scripts/self_check_scripts.py
  "$PYTHON_BIN" scripts/self_check_247.py
  "$PYTHON_BIN" scripts/self_check_realtime.py
}

print_next_steps() {
  cat <<'EOF'

Deployment bootstrap finished.

Next:
  cd /root/autodl-tmp/aishuziren/ai-live-mvp
  nano .env

Set:
  ADMIN_TOKEN=your-long-random-token
  DEEPSEEK_API_KEY=your-key
  GPT_SOVITS_REF_AUDIO_PATH=/root/autodl-tmp/gpt-sovits/your_ref.wav
  GPT_SOVITS_PROMPT_TEXT=your reference audio text

Start:
  python3 scripts/run_247.py --env .env --print-plan
  python3 scripts/run_247.py --env .env

Open the provider's port mapping for container port 8765, then visit:
  http://<mapped-host>:<mapped-port>/console?token=<ADMIN_TOKEN>

EOF
}

main() {
  install_system_packages
  prepare_project
  prepare_echomimic
  prepare_gpt_sovits_optional
  write_env
  install_python_deps
  verify_paths
  run_self_checks
  print_next_steps
}

main "$@"
