from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.rtmp import build_ffmpeg_smoke_command, probe_ffmpeg


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a local FFmpeg encode smoke test.")
    parser.add_argument("--ffmpeg-path", default="ffmpeg")
    parser.add_argument("--ffprobe-path", default="ffprobe")
    parser.add_argument("--output", default=str(PROJECT_ROOT / "output" / "rtmp-smoke" / "probe.flv"))
    parser.add_argument("--duration-seconds", type=int, default=2)
    args = parser.parse_args()

    ffmpeg_probe = probe_ffmpeg(args.ffmpeg_path)
    if not ffmpeg_probe["available"]:
        raise SystemExit(f"ffmpeg unavailable: {ffmpeg_probe['error']}")

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = build_ffmpeg_smoke_command(args.ffmpeg_path, output_path, args.duration_seconds)
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        raise SystemExit((completed.stderr or completed.stdout or "ffmpeg smoke failed").strip())
    if not output_path.exists() or output_path.stat().st_size <= 0:
        raise SystemExit(f"ffmpeg smoke output missing or empty: {output_path}")

    probe = subprocess.run(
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
    if probe.returncode != 0:
        raise SystemExit((probe.stderr or probe.stdout or "ffprobe failed").strip())

    info = json.loads(probe.stdout or "{}")
    result = {
        "ok": True,
        "output": str(output_path),
        "bytes": output_path.stat().st_size,
        "ffmpeg": ffmpeg_probe,
        "ffprobe": info,
    }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
