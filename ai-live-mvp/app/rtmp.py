from __future__ import annotations

import subprocess
from pathlib import Path

from app.runtime_config import Live247Config


def normalize_rtmp_url(base_url: str, stream_key: str) -> str:
    base_url = base_url.strip()
    stream_key = stream_key.strip()
    if not stream_key:
        return base_url
    return f"{base_url.rstrip('/')}/{stream_key.lstrip('/')}"


def build_ffmpeg_command(config: Live247Config) -> list[str]:
    if not config.rtmp_enabled or not config.rtmp_url:
        return []

    command = [config.ffmpeg_path, "-hide_banner", "-loglevel", "warning"]
    mode = config.rtmp_capture_mode
    target = config.rtmp_capture_target

    if mode == "gdigrab":
        if not target:
            raise ValueError("RTMP_CAPTURE_TARGET is required when RTMP_CAPTURE_MODE=gdigrab.")
        command += ["-f", "gdigrab", "-framerate", "30", "-i", f"title={target}"]
    elif mode == "dshow":
        if not target:
            raise ValueError("RTMP_CAPTURE_TARGET is required when RTMP_CAPTURE_MODE=dshow.")
        command += ["-f", "dshow", "-i", f"video={target}"]
    elif mode == "file":
        if not target:
            raise ValueError("RTMP_CAPTURE_TARGET is required when RTMP_CAPTURE_MODE=file.")
        command += ["-re", "-stream_loop", "-1", "-i", target]
    else:
        raise ValueError("RTMP_CAPTURE_MODE must be one of gdigrab, dshow, or file when RTMP is enabled.")

    if config.rtmp_audio_source:
        command += ["-f", "dshow", "-i", f"audio={config.rtmp_audio_source}"]

    command += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        "2500k",
        "-maxrate",
        "2500k",
        "-bufsize",
        "5000k",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-f",
        "flv",
        config.rtmp_url,
    ]
    return command


def probe_ffmpeg(ffmpeg_path: str, timeout_seconds: int = 5) -> dict[str, object]:
    path = ffmpeg_path.strip() or "ffmpeg"
    try:
        completed = subprocess.run(
            [path, "-version"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired) as error:
        return {
            "available": False,
            "path": path,
            "version": "",
            "error": str(error),
        }
    output = (completed.stdout or completed.stderr or "").splitlines()
    version = output[0].strip() if output else ""
    return {
        "available": completed.returncode == 0,
        "path": path,
        "version": version,
        "error": "" if completed.returncode == 0 else (completed.stderr or completed.stdout or "").strip(),
    }


def build_rtmp_diagnostics(config: Live247Config, obs_program_url: str = "/obs/program") -> dict[str, object]:
    missing: list[str] = []
    if config.rtmp_enabled:
        if not config.rtmp_url_override and not config.rtmp_stream_key:
            missing.append("RTMP_STREAM_KEY or RTMP_URL")
        if not config.rtmp_url:
            missing.append("RTMP_BASE_URL or RTMP_URL")
        if config.rtmp_capture_mode in {"gdigrab", "dshow", "file"} and not config.rtmp_capture_target:
            missing.append("RTMP_CAPTURE_TARGET")
        if config.rtmp_capture_mode not in {"gdigrab", "dshow", "file"}:
            missing.append("RTMP_CAPTURE_MODE")

    command: list[str] = []
    command_error = ""
    if config.rtmp_enabled and not missing:
        try:
            command = build_ffmpeg_command(config)
        except ValueError as error:
            command_error = str(error)
            missing.append(command_error)

    ffmpeg = probe_ffmpeg(config.ffmpeg_path)
    masked_command = [_mask_secret(part, config.rtmp_stream_key) for part in command]
    return {
        "enabled": config.rtmp_enabled,
        "ok": config.rtmp_enabled and not missing and bool(command) and bool(ffmpeg["available"]),
        "missing": missing,
        "ffmpeg": ffmpeg,
        "rtmp_url": _mask_secret(config.rtmp_url, config.rtmp_stream_key),
        "capture_mode": config.rtmp_capture_mode,
        "capture_target": config.rtmp_capture_target,
        "audio_source": config.rtmp_audio_source,
        "command_preview": masked_command,
        "command_error": command_error,
        "obs_program_url": obs_program_url,
        "note": "Use OBS/FFmpeg with the platform-provided RTMP URL and stream key. Douyin rules must be verified in Douyin Live Companion or official platform settings.",
    }


def build_ffmpeg_smoke_command(ffmpeg_path: str, output_path: Path, duration_seconds: int = 2) -> list[str]:
    duration = max(1, int(duration_seconds))
    return [
        ffmpeg_path.strip() or "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=1280x720:rate=30",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=1000:sample_rate=44100",
        "-t",
        str(duration),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-f",
        "flv",
        str(output_path),
    ]


def build_local_rtmp_receive_command(
    ffmpeg_path: str,
    listen_url: str,
    output_path: Path,
    timeout_seconds: int = 10,
) -> list[str]:
    timeout = max(3, int(timeout_seconds))
    return [
        ffmpeg_path.strip() or "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-y",
        "-listen",
        "1",
        "-i",
        listen_url,
        "-t",
        str(timeout),
        "-c",
        "copy",
        "-f",
        "flv",
        str(output_path),
    ]


def build_local_rtmp_push_command(ffmpeg_path: str, target_url: str, duration_seconds: int = 2) -> list[str]:
    duration = max(1, int(duration_seconds))
    return [
        ffmpeg_path.strip() or "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-re",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=640x360:rate=30",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=1000:sample_rate=44100",
        "-t",
        str(duration),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-f",
        "flv",
        target_url,
    ]


def _mask_secret(value: str, secret: str) -> str:
    text = str(value)
    secret = str(secret).strip()
    if not secret:
        return text
    return text.replace(secret, "****")
