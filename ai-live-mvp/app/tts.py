from __future__ import annotations

import wave
from pathlib import Path

from app.models import ScriptSegment


def estimate_duration_ms(text: str) -> int:
    duration = max(2500, min(9000, len(text) * 180))
    return duration


def synthesize_speech(segment: ScriptSegment, output_dir: Path) -> tuple[Path, int]:
    output_dir.mkdir(parents=True, exist_ok=True)
    duration_ms = estimate_duration_ms(segment.text)
    output_path = output_dir / f"{segment.segment_id}.wav"

    sample_rate = 16000
    sample_width = 2
    frame_count = int(sample_rate * duration_ms / 1000)
    silence = b"\x00\x00" * frame_count

    with wave.open(str(output_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(sample_width)
        wav.setframerate(sample_rate)
        wav.writeframes(silence)

    return output_path, duration_ms
