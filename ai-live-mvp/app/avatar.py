from __future__ import annotations

from pathlib import Path

from app.models import ScriptSegment


def render_avatar_clip(audio_path: Path, segment: ScriptSegment, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{segment.segment_id}.placeholder.txt"
    output_path.write_text(
        "\n".join(
            [
                "数字人视频占位文件",
                f"segment_id: {segment.segment_id}",
                f"deal_id: {segment.deal_id}",
                f"kind: {segment.kind}",
                f"audio_path: {audio_path}",
                f"text: {segment.text}",
                "",
                "后续将这里替换为真实 mp4 输出。",
            ]
        ),
        encoding="utf-8",
    )
    return output_path
