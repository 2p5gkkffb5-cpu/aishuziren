from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.rtmp import (
    build_ffmpeg_command,
    build_ffmpeg_smoke_command,
    build_local_rtmp_receive_command,
    probe_ffmpeg,
)
from app.runtime_config import Live247Config


def build_file_mode_config(ffmpeg_path: str, input_file: Path, rtmp_url: str) -> Live247Config:
    return Live247Config.from_mapping(
        {
            "RTMP_ENABLED": "true",
            "RTMP_URL": rtmp_url,
            "RTMP_CAPTURE_MODE": "file",
            "RTMP_CAPTURE_TARGET": str(input_file),
            "FFMPEG_PATH": ffmpeg_path,
        }
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run RTMP smoke through production file-mode FFmpeg command.")
    parser.add_argument("--ffmpeg-path", default="ffmpeg")
    parser.add_argument("--ffprobe-path", default="ffprobe")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--duration-seconds", type=int, default=2)
    parser.add_argument("--source", default=str(PROJECT_ROOT / "output" / "rtmp-smoke" / "file-source.flv"))
    parser.add_argument("--output", default=str(PROJECT_ROOT / "output" / "rtmp-smoke" / "file-mode-received.flv"))
    args = parser.parse_args()

    ffmpeg_probe = probe_ffmpeg(args.ffmpeg_path)
    if not ffmpeg_probe["available"]:
        raise SystemExit(f"ffmpeg unavailable: {ffmpeg_probe['error']}")

    source_path = Path(args.source)
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_command = build_ffmpeg_smoke_command(args.ffmpeg_path, source_path, args.duration_seconds)
    source_result = subprocess.run(source_command, capture_output=True, text=True, check=False)
    if source_result.returncode != 0:
        raise SystemExit((source_result.stderr or source_result.stdout or "source generation failed").strip())
    if not source_path.exists() or source_path.stat().st_size <= 0:
        raise SystemExit(f"source file missing or empty: {source_path}")

    port = args.port or _find_free_port(args.host)
    rtmp_url = f"rtmp://{args.host}:{port}/live/file-mode"
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        output_path.unlink()

    receive_command = build_local_rtmp_receive_command(
        args.ffmpeg_path,
        rtmp_url,
        output_path,
        timeout_seconds=max(6, args.duration_seconds + 5),
    )
    push_config = build_file_mode_config(args.ffmpeg_path, source_path, rtmp_url)
    push_command = build_ffmpeg_command(push_config)

    receiver = subprocess.Popen(receive_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        time.sleep(1.0)
        sender = subprocess.Popen(push_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(max(1, args.duration_seconds))
        if sender.poll() is None:
            sender.terminate()
        try:
            sender_stdout, sender_stderr = sender.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            sender.kill()
            sender_stdout, sender_stderr = sender.communicate(timeout=5)
        try:
            receiver_stdout, receiver_stderr = receiver.communicate(timeout=args.duration_seconds + 8)
        except subprocess.TimeoutExpired:
            receiver.terminate()
            receiver_stdout, receiver_stderr = receiver.communicate(timeout=5)
        if receiver.returncode not in {0, 255}:
            raise RuntimeError((receiver_stderr or receiver_stdout or "file-mode RTMP receiver failed").strip())
    finally:
        if receiver.poll() is None:
            receiver.terminate()
            try:
                receiver.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                receiver.kill()

    if not output_path.exists() or output_path.stat().st_size <= 0:
        raise SystemExit(f"file-mode RTMP output missing or empty: {output_path}")

    ffprobe = subprocess.run(
        [
            args.ffprobe_path,
            "-v",
            "error",
            "-show_entries",
            "format=format_name,duration",
            "-of",
            "json",
            str(output_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if ffprobe.returncode != 0:
        raise SystemExit((ffprobe.stderr or ffprobe.stdout or "ffprobe failed").strip())

    result = {
        "ok": True,
        "rtmp_url": rtmp_url,
        "source": str(source_path),
        "output": str(output_path),
        "bytes": output_path.stat().st_size,
        "ffmpeg": ffmpeg_probe,
        "ffprobe": json.loads(ffprobe.stdout or "{}"),
        "command_uses_build_ffmpeg_command": True,
        "sender_returncode": sender.returncode,
    }
    print(json.dumps(result, ensure_ascii=False))


def _find_free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


if __name__ == "__main__":
    main()
