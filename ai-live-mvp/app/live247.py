from __future__ import annotations

import sys
from pathlib import Path

from app.rtmp import build_ffmpeg_command
from app.runtime_config import Live247Config
from app.supervisor import ManagedProcessSpec


def build_service_specs(config: Live247Config, project_root: Path) -> list[ManagedProcessSpec]:
    specs: list[ManagedProcessSpec] = []

    if config.avatar_mode == "mock":
        specs.append(
            ManagedProcessSpec(
                name="avatar-mock",
                command=[
                    sys.executable,
                    str(project_root / "scripts" / "run_mock_avatar_service.py"),
                    "--host",
                    config.avatar_host,
                    "--port",
                    str(config.avatar_port),
                ],
                cwd=project_root,
            )
        )
    elif config.avatar_mode == "musetalk":
        specs.append(
            ManagedProcessSpec(
                name="avatar-musetalk",
                command=[
                    sys.executable,
                    str(project_root / "scripts" / "run_musetalk_avatar_service.py"),
                    "--host",
                    config.avatar_host,
                    "--port",
                    str(config.avatar_port),
                ],
                cwd=project_root,
            )
        )
    elif config.avatar_mode == "echomimic":
        command = [
            sys.executable,
            str(project_root / "scripts" / "run_echomimic_avatar_service.py"),
            "--host",
            config.avatar_host,
            "--port",
            str(config.avatar_port),
        ]
        if config.echomimic_dir:
            command.extend(["--echomimic-dir", config.echomimic_dir])
        if config.echomimic_models_dir:
            command.extend(["--models-dir", config.echomimic_models_dir])
        if config.echomimic_python:
            command.extend(["--python-executable", config.echomimic_python])
        if config.echomimic_source_image:
            command.extend(["--source-image", str(project_root / config.echomimic_source_image)])
        if config.echomimic_prompt:
            command.extend(["--prompt", config.echomimic_prompt])
        if config.echomimic_seed != -1:
            command.extend(["--seed", str(config.echomimic_seed)])
        specs.append(
            ManagedProcessSpec(
                name="avatar-echomimic",
                command=command,
                cwd=project_root,
            )
        )
    elif config.avatar_mode == "flashhead":
        command = [
            sys.executable,
            str(project_root / "scripts" / "run_flashhead_avatar_service.py"),
            "--host",
            config.avatar_host,
            "--port",
            str(config.avatar_port),
        ]
        if config.flashhead_dir:
            command.extend(["--flashhead-dir", config.flashhead_dir])
        if config.flashhead_ckpt_dir:
            command.extend(["--ckpt-dir", config.flashhead_ckpt_dir])
        if config.flashhead_wav2vec_dir:
            command.extend(["--wav2vec-dir", config.flashhead_wav2vec_dir])
        if config.flashhead_python:
            command.extend(["--python-executable", config.flashhead_python])
        if config.flashhead_source_image:
            command.extend(["--source-image", str(_resolve_project_path(project_root, config.flashhead_source_image))])
        if config.flashhead_model_type:
            command.extend(["--model-type", config.flashhead_model_type])
        if config.flashhead_audio_encode_mode:
            command.extend(["--audio-encode-mode", config.flashhead_audio_encode_mode])
        command.extend(["--seed", str(config.flashhead_seed)])
        if config.flashhead_use_face_crop:
            command.append("--use-face-crop")
        specs.append(
            ManagedProcessSpec(
                name="avatar-flashhead",
                command=command,
                cwd=project_root,
            )
        )

    specs.append(
        ManagedProcessSpec(
            name="realtime",
            command=[
                sys.executable,
                str(project_root / "scripts" / "run_realtime.py"),
                "--host",
                config.live_host,
                "--port",
                str(config.live_port),
                "--avatar-source-url",
                config.avatar_source_url,
                "--db-path",
                str(config.live_db_path),
                "--admin-token",
                config.admin_token,
                "--danmaku-provider",
                config.danmaku_provider,
                "--douyin-live-id",
                config.douyin_live_id,
                "--douyin-cookie",
                config.douyin_cookie,
                "--comment-reply-cooldown-seconds",
                str(config.comment_reply_cooldown_seconds),
                "--avatar-speak-max-attempts",
                str(config.avatar_speak_max_attempts),
                "--avatar-speak-retry-delay-seconds",
                str(config.avatar_speak_retry_delay_seconds),
            ],
            cwd=project_root,
        )
    )

    if config.live_task_auto_enabled:
        worker_command = [
            sys.executable,
            str(project_root / "scripts" / "run_live_task_worker.py"),
            "--base-url",
            f"http://127.0.0.1:{config.live_port}",
            "--interval-seconds",
            str(config.live_task_tick_seconds),
        ]
        if config.admin_token:
            worker_command.extend(["--admin-token", config.admin_token])
        if config.live_task_deal_id:
            worker_command.extend(["--deal-id", config.live_task_deal_id])
        specs.append(
            ManagedProcessSpec(
                name="live-task-worker",
                command=worker_command,
                cwd=project_root,
            )
        )

    ffmpeg_command = build_ffmpeg_command(config)
    if ffmpeg_command:
        specs.append(
            ManagedProcessSpec(
                name="rtmp-pusher",
                command=ffmpeg_command,
                cwd=project_root,
            )
        )

    return specs


def _resolve_project_path(project_root: Path, raw_path: str) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        return path
    return project_root / path
