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

from app.rtmp import build_local_rtmp_push_command, build_local_rtmp_receive_command, probe_ffmpeg


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a local RTMP sender/receiver smoke test.")
    parser.add_argument("--ffmpeg-path", default="ffmpeg")
    parser.add_argument("--ffprobe-path", default="ffprobe")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--duration-seconds", type=int, default=2)
    parser.add_argument("--output", default=str(PROJECT_ROOT / "output" / "rtmp-smoke" / "received.flv"))
    args = parser.parse_args()

    ffmpeg_probe = probe_ffmpeg(args.ffmpeg_path)
    if not ffmpeg_probe["available"]:
        raise SystemExit(f"ffmpeg unavailable: {ffmpeg_probe['error']}")

    port = args.port or _find_free_port(args.host)
    rtmp_url = f"rtmp://{args.host}:{port}/live/test"
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        output_path.unlink()

    receive_command = build_local_rtmp_receive_command(
        args.ffmpeg_path,
        rtmp_url,
        output_path,
        timeout_seconds=max(5, args.duration_seconds + 4),
    )
    push_command = build_local_rtmp_push_command(args.ffmpeg_path, rtmp_url, args.duration_seconds)

    receiver = subprocess.Popen(receive_command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        time.sleep(1.0)
        sender = subprocess.run(push_command, capture_output=True, text=True, timeout=args.duration_seconds + 10, check=False)
        if sender.returncode != 0:
            raise RuntimeError((sender.stderr or sender.stdout or "local RTMP sender failed").strip())
        try:
            receiver_stdout, receiver_stderr = receiver.communicate(timeout=args.duration_seconds + 8)
        except subprocess.TimeoutExpired:
            receiver.terminate()
            receiver_stdout, receiver_stderr = receiver.communicate(timeout=5)
        if receiver.returncode not in {0, 255}:
            raise RuntimeError((receiver_stderr or receiver_stdout or "local RTMP receiver failed").strip())
    finally:
        if receiver.poll() is None:
            receiver.terminate()
            try:
                receiver.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                receiver.kill()

    if not output_path.exists() or output_path.stat().st_size <= 0:
        raise SystemExit(f"local RTMP output missing or empty: {output_path}")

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
        "output": str(output_path),
        "bytes": output_path.stat().st_size,
        "ffmpeg": ffmpeg_probe,
        "ffprobe": json.loads(ffprobe.stdout or "{}"),
    }
    print(json.dumps(result, ensure_ascii=False))


def _find_free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


if __name__ == "__main__":
    main()
