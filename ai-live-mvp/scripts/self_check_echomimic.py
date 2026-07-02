from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.live247 import build_service_specs
from app.runtime_config import Live247Config
from scripts.run_echomimic_avatar_service import (
    EchoMimicAvatarRuntime,
    detect_echomimic_dir,
    detect_models_dir,
    detect_python_executable,
    render_avatar_page,
)


def main() -> None:
    echomimic_dir = detect_echomimic_dir("")
    models_dir = detect_models_dir("")
    python_executable = detect_python_executable("", echomimic_dir)

    assert (echomimic_dir / "app.py").exists()
    assert (echomimic_dir / "config" / "config.yaml").exists()
    assert (models_dir / "Wan2.1-Fun-1.3B-InP").exists()
    assert (models_dir / "wav2vec2-base-960h").exists()
    assert python_executable.exists()

    runtime = EchoMimicAvatarRuntime(
        echomimic_dir=echomimic_dir,
        models_dir=models_dir,
        python_executable=python_executable,
        source_image=PROJECT_ROOT / "data" / "avatars" / "main_host" / "4shitu.png",
        host="127.0.0.1",
        port=9002,
        auto_generate=False,
    )
    health = runtime.health()
    assert health["ok"] is True
    assert health["service"] == "echomimic-avatar"
    assert health["ready"] is True
    assert health["generation_enabled"] is False
    assert health["missing_required_paths"] == []

    html = render_avatar_page(runtime.status())
    assert "EchoMimicV3 Avatar" in html
    assert "/media/latest.mp4" not in html

    config = Live247Config.from_mapping({"AVATAR_MODE": "echomimic"})
    assert config.avatar_port == 9002
    assert config.avatar_source_url == "http://127.0.0.1:9002/avatar"
    specs = build_service_specs(config, PROJECT_ROOT)
    assert specs[0].name == "avatar-echomimic"
    assert specs[0].command[1].endswith("run_echomimic_avatar_service.py")

    print("echomimic self-check passed")


if __name__ == "__main__":
    main()
