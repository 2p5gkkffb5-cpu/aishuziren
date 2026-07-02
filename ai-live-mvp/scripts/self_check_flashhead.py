from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.live247 import build_service_specs
from app.runtime_config import Live247Config
from scripts.run_flashhead_avatar_service import (
    FlashHeadAvatarRuntime,
    build_flashhead_command,
    detect_ckpt_dir,
    detect_flashhead_dir,
    detect_python_executable,
    detect_wav2vec_dir,
    render_avatar_page,
)


def main() -> None:
    fixture_root = PROJECT_ROOT / "output" / "self_check_flashhead"
    flashhead_dir = fixture_root / "SoulX-FlashHead"
    ckpt_dir = fixture_root / "models" / "SoulX-FlashHead-1_3B"
    wav2vec_dir = fixture_root / "models" / "wav2vec2-base-960h"
    source_image = fixture_root / "avatar.png"

    (flashhead_dir / "flash_head").mkdir(parents=True, exist_ok=True)
    (ckpt_dir).mkdir(parents=True, exist_ok=True)
    (wav2vec_dir).mkdir(parents=True, exist_ok=True)
    (flashhead_dir / "generate_video.py").write_text("print('fake flashhead')\n", encoding="utf-8")
    source_image.write_bytes(b"fake-png")

    assert detect_flashhead_dir(str(flashhead_dir)) == flashhead_dir.resolve()
    assert detect_python_executable("", flashhead_dir).exists()
    missing_ckpt = fixture_root / "missing" / "SoulX-FlashHead-1_3B"
    missing_wav2vec = fixture_root / "missing" / "wav2vec2-base-960h"
    assert detect_ckpt_dir(str(missing_ckpt), flashhead_dir) == missing_ckpt.resolve()
    assert detect_wav2vec_dir(str(missing_wav2vec), flashhead_dir) == missing_wav2vec.resolve()

    runtime = FlashHeadAvatarRuntime(
        flashhead_dir=flashhead_dir,
        ckpt_dir=ckpt_dir,
        wav2vec_dir=wav2vec_dir,
        python_executable=Path(sys.executable),
        source_image=source_image,
        host="127.0.0.1",
        port=9003,
        model_type="lite",
        audio_encode_mode="stream",
        seed=77,
        use_face_crop=False,
        auto_generate=False,
    )
    health = runtime.health()
    assert health["ok"] is True
    assert health["ready"] is True
    assert health["service"] == "flashhead-avatar"
    assert health["generation_enabled"] is False
    assert health["missing_required_paths"] == []

    accepted = runtime.enqueue_speak({"text": "hello", "deal_id": "D001"})
    assert accepted["accepted"] is True
    assert accepted["avatar_url"] == "http://127.0.0.1:9003/avatar"
    assert runtime.status()["latest_job"]["status"] == "accepted-dry-run"

    html = render_avatar_page(runtime.status())
    assert "SoulX-FlashHead Avatar" in html
    assert "/media/latest.mp4" not in html

    command = build_flashhead_command(
        python_executable=Path(sys.executable),
        flashhead_dir=flashhead_dir,
        ckpt_dir=ckpt_dir,
        wav2vec_dir=wav2vec_dir,
        source_image=source_image,
        audio_path=fixture_root / "speech.wav",
        output_path=fixture_root / "output.mp4",
        model_type="lite",
        audio_encode_mode="stream",
        seed=77,
        use_face_crop=True,
    )
    joined = " ".join(command)
    assert command[0] == str(Path(sys.executable))
    assert str(flashhead_dir / "generate_video.py") in command
    assert "--ckpt_dir" in command
    assert str(ckpt_dir) in command
    assert "--wav2vec_dir" in command
    assert str(wav2vec_dir) in command
    assert "--model_type" in command
    assert "lite" in command
    assert "--audio_encode_mode" in command
    assert "stream" in command
    assert "--use_face_crop" in joined

    config = Live247Config.from_mapping(
        {
            "AVATAR_MODE": "flashhead",
            "FLASHHEAD_DIR": str(flashhead_dir),
            "FLASHHEAD_CKPT_DIR": str(ckpt_dir),
            "FLASHHEAD_WAV2VEC_DIR": str(wav2vec_dir),
            "FLASHHEAD_SOURCE_IMAGE": str(source_image),
            "FLASHHEAD_MODEL_TYPE": "lite",
            "FLASHHEAD_SEED": "77",
            "FLASHHEAD_USE_FACE_CROP": "true",
        }
    )
    assert config.avatar_port == 9003
    assert config.avatar_source_url == "http://127.0.0.1:9003/avatar"

    specs = build_service_specs(config, PROJECT_ROOT)
    assert specs[0].name == "avatar-flashhead"
    assert "run_flashhead_avatar_service.py" in specs[0].command[1]
    assert "--flashhead-dir" in specs[0].command
    assert str(flashhead_dir) in specs[0].command
    assert "--ckpt-dir" in specs[0].command
    assert str(ckpt_dir) in specs[0].command
    assert "--wav2vec-dir" in specs[0].command
    assert str(wav2vec_dir) in specs[0].command
    assert "--model-type" in specs[0].command
    assert "lite" in specs[0].command
    assert "--seed" in specs[0].command
    assert "77" in specs[0].command
    assert "--use-face-crop" in specs[0].command

    print("flashhead self-check passed")


if __name__ == "__main__":
    main()
