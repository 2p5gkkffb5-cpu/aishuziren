from __future__ import annotations

from pathlib import Path

from app.models import ScriptSegment
from app.tts_adapter import estimate_duration_ms, synthesize_text


def synthesize_speech(segment: ScriptSegment, output_dir: Path) -> tuple[Path, int]:
    result = synthesize_text(segment.text, output_dir, file_stem=segment.segment_id)
    return result.path, result.duration_ms
