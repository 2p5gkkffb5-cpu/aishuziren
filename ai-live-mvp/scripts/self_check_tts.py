from __future__ import annotations

import sys
import wave
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.models import ScriptSegment
from app.tts import synthesize_speech
from app.tts_adapter import synthesize_text


def main() -> None:
    output_dir = PROJECT_ROOT / "output" / "self_check_tts"
    result = synthesize_text("今天测试真实语音生成。", output_dir, file_stem="tts_check")

    assert result.path.exists()
    assert result.path.suffix == ".wav"
    assert result.duration_ms > 0
    assert result.provider in {"windows-sapi", "gpt-sovits", "silence-fallback"}

    with wave.open(str(result.path), "rb") as wav:
        frames = wav.readframes(wav.getnframes())
        assert wav.getnchannels() == 1
        assert wav.getframerate() >= 16000

    if result.provider in {"windows-sapi", "gpt-sovits"}:
        assert any(byte != 0 for byte in frames), "TTS output should not be silent."

    segment = ScriptSegment(
        segment_id="DTEST_tts",
        deal_id="DTEST",
        kind="test",
        text="这是一条脚本段落语音。",
        priority=1,
    )
    segment_result = synthesize_text(segment.text, output_dir, file_stem=segment.segment_id)
    assert segment_result.path.name == "DTEST_tts.wav"

    legacy_path, legacy_duration_ms = synthesize_speech(segment, output_dir)
    assert legacy_path.exists()
    assert legacy_duration_ms > 0

    print("tts self-check passed")


if __name__ == "__main__":
    main()
