from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class Live247Config:
    live_host: str = "127.0.0.1"
    live_port: int = 8765
    live_db_path: Path = Path("output/live.db")
    admin_token: str = ""
    avatar_mode: str = "none"
    avatar_host: str = "127.0.0.1"
    avatar_port: int = 9000
    avatar_source_url_override: str = ""
    echomimic_dir: str = ""
    echomimic_models_dir: str = ""
    echomimic_python: str = ""
    echomimic_source_image: str = ""
    echomimic_prompt: str = ""
    echomimic_seed: int = -1
    flashhead_dir: str = ""
    flashhead_ckpt_dir: str = ""
    flashhead_wav2vec_dir: str = ""
    flashhead_python: str = ""
    flashhead_source_image: str = ""
    flashhead_model_type: str = "lite"
    flashhead_audio_encode_mode: str = "stream"
    flashhead_seed: int = 42
    flashhead_use_face_crop: bool = False
    rtmp_enabled: bool = False
    rtmp_base_url: str = ""
    rtmp_stream_key: str = ""
    rtmp_url_override: str = ""
    rtmp_capture_mode: str = "none"
    rtmp_capture_target: str = ""
    rtmp_audio_source: str = ""
    ffmpeg_path: str = "ffmpeg"
    danmaku_provider: str = "mock"
    douyin_live_id: str = ""
    douyin_cookie: str = ""
    comment_reply_cooldown_seconds: int = 8
    avatar_speak_max_attempts: int = 3
    avatar_speak_retry_delay_seconds: float = 0.25
    live_task_auto_enabled: bool = False
    live_task_tick_seconds: int = 20
    live_task_deal_id: str = ""
    restart_delay_seconds: int = 5
    max_restart_delay_seconds: int = 60

    @classmethod
    def from_env_file(cls, env_file: Path) -> "Live247Config":
        values = _read_env_file(env_file)
        return cls.from_mapping({**values, **os.environ})

    @classmethod
    def from_mapping(cls, values: Mapping[str, str]) -> "Live247Config":
        rtmp_base_url = _str(values, "RTMP_BASE_URL", "")
        rtmp_stream_key = _str(values, "RTMP_STREAM_KEY", "")
        rtmp_url_override = _str(values, "RTMP_URL", "")
        rtmp_enabled = _bool(values, "RTMP_ENABLED", bool(rtmp_url_override or rtmp_base_url))
        avatar_mode = _str(values, "AVATAR_MODE", "none").lower()
        return cls(
            live_host=_str(values, "LIVE_HOST", "127.0.0.1"),
            live_port=_int(values, "LIVE_PORT", 8765),
            live_db_path=Path(_str(values, "LIVE_DB_PATH", "output/live.db")),
            admin_token=_str(values, "ADMIN_TOKEN", ""),
            avatar_mode=avatar_mode,
            avatar_host=_str(values, "AVATAR_HOST", "127.0.0.1"),
            avatar_port=_int(values, "AVATAR_PORT", _default_avatar_port(avatar_mode)),
            avatar_source_url_override=_str(values, "AVATAR_SOURCE_URL", ""),
            echomimic_dir=_str(values, "ECHOMIMIC_V3_DIR", ""),
            echomimic_models_dir=_str(values, "ECHOMIMIC_V3_MODELS_DIR", ""),
            echomimic_python=_str(values, "ECHOMIMIC_V3_PYTHON", ""),
            echomimic_source_image=_str(values, "ECHOMIMIC_V3_SOURCE_IMAGE", ""),
            echomimic_prompt=_str(values, "ECHOMIMIC_V3_PROMPT", ""),
            echomimic_seed=_int(values, "ECHOMIMIC_V3_SEED", -1),
            flashhead_dir=_str(values, "FLASHHEAD_DIR", ""),
            flashhead_ckpt_dir=_str(values, "FLASHHEAD_CKPT_DIR", ""),
            flashhead_wav2vec_dir=_str(values, "FLASHHEAD_WAV2VEC_DIR", ""),
            flashhead_python=_str(values, "FLASHHEAD_PYTHON", ""),
            flashhead_source_image=_str(values, "FLASHHEAD_SOURCE_IMAGE", ""),
            flashhead_model_type=_str(values, "FLASHHEAD_MODEL_TYPE", "lite").lower(),
            flashhead_audio_encode_mode=_str(values, "FLASHHEAD_AUDIO_ENCODE_MODE", "stream").lower(),
            flashhead_seed=_int(values, "FLASHHEAD_SEED", 42),
            flashhead_use_face_crop=_bool(values, "FLASHHEAD_USE_FACE_CROP", False),
            rtmp_enabled=rtmp_enabled,
            rtmp_base_url=rtmp_base_url,
            rtmp_stream_key=rtmp_stream_key,
            rtmp_url_override=rtmp_url_override,
            rtmp_capture_mode=_str(values, "RTMP_CAPTURE_MODE", "none").lower(),
            rtmp_capture_target=_str(values, "RTMP_CAPTURE_TARGET", ""),
            rtmp_audio_source=_str(values, "RTMP_AUDIO_SOURCE", ""),
            ffmpeg_path=_str(values, "FFMPEG_PATH", "ffmpeg"),
            danmaku_provider=_str(values, "DANMAKU_PROVIDER", "mock").lower(),
            douyin_live_id=_str(values, "DOUYIN_LIVE_ID", ""),
            douyin_cookie=_str(values, "DOUYIN_COOKIE", ""),
            comment_reply_cooldown_seconds=_int(values, "COMMENT_REPLY_COOLDOWN_SECONDS", 8),
            avatar_speak_max_attempts=_int(values, "AVATAR_SPEAK_MAX_ATTEMPTS", 3),
            avatar_speak_retry_delay_seconds=_float(values, "AVATAR_SPEAK_RETRY_DELAY_SECONDS", 0.25),
            live_task_auto_enabled=_bool(values, "LIVE_TASK_AUTO_ENABLED", False),
            live_task_tick_seconds=_int(values, "LIVE_TASK_TICK_SECONDS", 20),
            live_task_deal_id=_str(values, "LIVE_TASK_DEAL_ID", ""),
            restart_delay_seconds=_int(values, "PROCESS_RESTART_DELAY_SECONDS", 5),
            max_restart_delay_seconds=_int(values, "PROCESS_MAX_RESTART_DELAY_SECONDS", 60),
        )

    @property
    def avatar_source_url(self) -> str:
        if self.avatar_source_url_override:
            return self.avatar_source_url_override
        if self.avatar_mode in {"mock", "musetalk", "echomimic", "flashhead"}:
            return f"http://{self.avatar_host}:{self.avatar_port}/avatar"
        return ""

    @property
    def rtmp_url(self) -> str:
        if self.rtmp_url_override:
            return self.rtmp_url_override
        if not self.rtmp_base_url:
            return ""
        base = self.rtmp_base_url.rstrip("/")
        key = self.rtmp_stream_key.lstrip("/")
        return f"{base}/{key}" if key else base


def _default_avatar_port(mode: str) -> int:
    if mode == "musetalk":
        return 9001
    if mode == "echomimic":
        return 9002
    if mode == "flashhead":
        return 9003
    return 9000


def load_env_file(path: Path, override: bool = False) -> dict[str, str]:
    values = _read_env_file(path)
    for key, value in values.items():
        if override or key not in os.environ:
            os.environ[key] = value
    return values


def _str(values: Mapping[str, str], key: str, default: str) -> str:
    return str(values.get(key, default)).strip()


def _int(values: Mapping[str, str], key: str, default: int) -> int:
    raw = _str(values, key, str(default))
    try:
        return int(raw)
    except ValueError:
        return default


def _float(values: Mapping[str, str], key: str, default: float) -> float:
    raw = _str(values, key, str(default))
    try:
        return float(raw)
    except ValueError:
        return default


def _bool(values: Mapping[str, str], key: str, default: bool) -> bool:
    raw = _str(values, key, "")
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    result: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        result[key.strip()] = value.strip().strip('"').strip("'")
    return result
