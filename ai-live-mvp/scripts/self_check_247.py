from __future__ import annotations

import sys
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.runtime_config import Live247Config, load_env_file
from app.live247 import build_service_specs
from app.rtmp import (
    build_ffmpeg_command,
    build_ffmpeg_smoke_command,
    build_local_rtmp_push_command,
    build_local_rtmp_receive_command,
    build_rtmp_diagnostics,
    normalize_rtmp_url,
    probe_ffmpeg,
)
from app.supervisor import ManagedProcessSpec, ProcessBackoff
from scripts.run_rtmp_file_mode_smoke import build_file_mode_config
from scripts.run_live_task_worker import avatar_job_ready, seconds_until_next_tick


def main() -> None:
    env_file = PROJECT_ROOT / "output" / "self_check_247.env"
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text(
        "\n".join(
            [
                "LIVE_HOST=0.0.0.0",
                "LIVE_PORT=8877",
                "ADMIN_TOKEN=secret-token",
                "AVATAR_MODE=mock",
                "AVATAR_PORT=9010",
                "RTMP_BASE_URL=rtmp://push.example.com/live",
                "RTMP_STREAM_KEY=abc123",
                "RTMP_CAPTURE_MODE=gdigrab",
                "RTMP_CAPTURE_TARGET=AI Live Program",
                "RTMP_AUDIO_SOURCE=Microphone Array",
                "FFMPEG_PATH=C:/ffmpeg/bin/ffmpeg.exe",
                "DANMAKU_PROVIDER=f2",
                "DOUYIN_LIVE_ID=277303127629",
                "DOUYIN_COOKIE=ttwid=test;",
                "COMMENT_REPLY_COOLDOWN_SECONDS=3",
                "AVATAR_SPEAK_MAX_ATTEMPTS=4",
                "AVATAR_SPEAK_RETRY_DELAY_SECONDS=2.5",
                "TTS_PROVIDER=gpt-sovits",
                "GPT_SOVITS_API_URL=http://127.0.0.1:9880",
                "GPT_SOVITS_REF_AUDIO_PATH=D:\\tts\\ref.wav",
                "GPT_SOVITS_PROMPT_TEXT=demo prompt text",
                "LIVE_TASK_AUTO_ENABLED=true",
                "LIVE_TASK_TICK_SECONDS=7",
                "LIVE_TASK_DEAL_ID=D002",
                "PROCESS_RESTART_DELAY_SECONDS=2",
                "PROCESS_MAX_RESTART_DELAY_SECONDS=30",
            ]
        ),
        encoding="utf-8",
    )

    old_tts_provider = os.environ.pop("TTS_PROVIDER", None)
    old_ref_audio = os.environ.pop("GPT_SOVITS_REF_AUDIO_PATH", None)
    old_prompt_text = os.environ.pop("GPT_SOVITS_PROMPT_TEXT", None)
    try:
        loaded_env = load_env_file(env_file)
        assert loaded_env["TTS_PROVIDER"] == "gpt-sovits"
        assert loaded_env["GPT_SOVITS_API_URL"] == "http://127.0.0.1:9880"
        assert loaded_env["GPT_SOVITS_REF_AUDIO_PATH"] == "D:\\tts\\ref.wav"
        assert loaded_env["GPT_SOVITS_PROMPT_TEXT"] == "demo prompt text"
        assert os.environ["TTS_PROVIDER"] == "gpt-sovits"
        os.environ["TTS_PROVIDER"] = "already-set"
        load_env_file(env_file)
        assert os.environ["TTS_PROVIDER"] == "already-set"
        load_env_file(env_file, override=True)
        assert os.environ["TTS_PROVIDER"] == "gpt-sovits"
    finally:
        for key, value in {
            "TTS_PROVIDER": old_tts_provider,
            "GPT_SOVITS_REF_AUDIO_PATH": old_ref_audio,
            "GPT_SOVITS_PROMPT_TEXT": old_prompt_text,
        }.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    config = Live247Config.from_env_file(env_file)
    assert config.live_host == "0.0.0.0"
    assert config.live_port == 8877
    assert config.avatar_mode == "mock"
    assert config.admin_token == "secret-token"
    assert config.avatar_source_url == "http://127.0.0.1:9010/avatar"
    assert config.live_db_path.name == "live.db"
    assert config.rtmp_url == "rtmp://push.example.com/live/abc123"
    assert config.rtmp_capture_mode == "gdigrab"
    assert config.danmaku_provider == "f2"
    assert config.douyin_live_id == "277303127629"
    assert config.douyin_cookie == "ttwid=test;"
    assert config.comment_reply_cooldown_seconds == 3
    assert config.avatar_speak_max_attempts == 4
    assert config.avatar_speak_retry_delay_seconds == 2.5
    assert config.live_task_auto_enabled is True
    assert config.live_task_tick_seconds == 7
    assert config.live_task_deal_id == "D002"
    assert config.restart_delay_seconds == 2
    assert config.max_restart_delay_seconds == 30

    assert normalize_rtmp_url("rtmp://x/live", "key") == "rtmp://x/live/key"
    assert normalize_rtmp_url("rtmp://x/live/", "/key") == "rtmp://x/live/key"
    assert normalize_rtmp_url("rtmp://x/live/key", "") == "rtmp://x/live/key"

    command = build_ffmpeg_command(config)
    joined = " ".join(command)
    assert command[0] == "C:/ffmpeg/bin/ffmpeg.exe"
    assert "-f gdigrab" in joined
    assert "title=AI Live Program" in joined
    assert "-f dshow" in joined
    assert "audio=Microphone Array" in joined
    assert command[-1] == "rtmp://push.example.com/live/abc123"

    missing_probe = probe_ffmpeg("definitely-missing-ffmpeg-binary")
    assert missing_probe["available"] is False
    assert missing_probe["path"] == "definitely-missing-ffmpeg-binary"
    assert missing_probe["error"]

    local_ffmpeg_config = Live247Config.from_mapping(
        {
            "RTMP_BASE_URL": "rtmp://push.example.com/live",
            "RTMP_STREAM_KEY": "abc123",
            "RTMP_CAPTURE_MODE": "gdigrab",
            "RTMP_CAPTURE_TARGET": "AI Live Program",
            "FFMPEG_PATH": "ffmpeg",
        }
    )
    diagnostics = build_rtmp_diagnostics(local_ffmpeg_config, obs_program_url="/obs/program")
    assert diagnostics["enabled"] is True
    assert diagnostics["ok"] is True
    assert diagnostics["obs_program_url"] == "/obs/program"
    assert diagnostics["ffmpeg"]["path"] == "ffmpeg"
    assert diagnostics["ffmpeg"]["available"] is True
    assert diagnostics["command_preview"][0] == "ffmpeg"
    assert diagnostics["missing"] == []
    assert "abc123" not in " ".join(diagnostics["command_preview"])
    assert "****" in " ".join(diagnostics["command_preview"])

    missing_config = Live247Config.from_mapping({"RTMP_ENABLED": "true", "RTMP_BASE_URL": "rtmp://push.example.com/live"})
    missing_diagnostics = build_rtmp_diagnostics(missing_config)
    assert missing_diagnostics["ok"] is False
    assert "RTMP_STREAM_KEY or RTMP_URL" in missing_diagnostics["missing"]

    smoke_command = build_ffmpeg_smoke_command("ffmpeg", PROJECT_ROOT / "output" / "rtmp-smoke" / "probe.flv", 2)
    assert smoke_command[0] == "ffmpeg"
    assert "-f" in smoke_command
    assert "lavfi" in smoke_command
    assert str(PROJECT_ROOT / "output" / "rtmp-smoke" / "probe.flv") == smoke_command[-1]

    local_rtmp_url = "rtmp://127.0.0.1:19350/live/test"
    receive_command = build_local_rtmp_receive_command(
        "ffmpeg",
        local_rtmp_url,
        PROJECT_ROOT / "output" / "rtmp-smoke" / "received.flv",
        timeout_seconds=8,
    )
    assert receive_command[:4] == ["ffmpeg", "-hide_banner", "-loglevel", "warning"]
    assert "-listen" in receive_command
    assert local_rtmp_url in receive_command
    assert str(PROJECT_ROOT / "output" / "rtmp-smoke" / "received.flv") == receive_command[-1]

    push_command = build_local_rtmp_push_command("ffmpeg", local_rtmp_url, duration_seconds=2)
    assert push_command[0] == "ffmpeg"
    assert "testsrc2=size=640x360:rate=30" in push_command
    assert push_command[-1] == local_rtmp_url

    file_mode_config = build_file_mode_config(
        ffmpeg_path="ffmpeg",
        input_file=PROJECT_ROOT / "output" / "rtmp-smoke" / "probe.flv",
        rtmp_url=local_rtmp_url,
    )
    file_mode_command = build_ffmpeg_command(file_mode_config)
    assert file_mode_config.rtmp_capture_mode == "file"
    assert str(PROJECT_ROOT / "output" / "rtmp-smoke" / "probe.flv") in file_mode_command
    assert file_mode_command[-1] == local_rtmp_url

    disabled = Live247Config.from_mapping({"RTMP_ENABLED": "false"})
    assert build_ffmpeg_command(disabled) == []

    spec = ManagedProcessSpec(
        name="demo",
        command=[sys.executable, "-c", "print('ok')"],
        cwd=PROJECT_ROOT,
        restart=True,
    )
    assert spec.name == "demo"
    assert spec.restart is True
    assert spec.command[0] == sys.executable

    backoff = ProcessBackoff(initial_seconds=2, max_seconds=9)
    assert [backoff.next_delay() for _ in range(5)] == [2, 4, 8, 9, 9]
    backoff.reset()
    assert backoff.next_delay() == 2

    assert seconds_until_next_tick({"live_task_next_tick_at": 100.0}, fallback_interval=20, now=90.0) == 10
    assert seconds_until_next_tick({"live_task_next_tick_at": 80.0}, fallback_interval=20, now=90.0) == 3
    assert seconds_until_next_tick({}, fallback_interval=20, now=90.0) == 20
    assert avatar_job_ready({"avatar_job_state": ""}) is True
    assert avatar_job_ready({"avatar_job_state": "ready"}) is True
    assert avatar_job_ready({"avatar_job_state": "failed"}) is True
    assert avatar_job_ready({"avatar_job_state": "accepted"}) is False
    assert avatar_job_ready({"avatar_job_state": "queued"}) is False
    assert avatar_job_ready({"avatar_job_state": "running"}) is False

    specs = build_service_specs(config, PROJECT_ROOT)
    assert [spec.name for spec in specs] == ["avatar-mock", "realtime", "live-task-worker", "rtmp-pusher"]
    assert specs[0].command[-1] == "9010"
    assert "--host" in specs[1].command
    assert "8877" in specs[1].command
    assert "--admin-token" in specs[1].command
    assert "secret-token" in specs[1].command
    assert "--danmaku-provider" in specs[1].command
    assert "f2" in specs[1].command
    assert "--douyin-live-id" in specs[1].command
    assert "277303127629" in specs[1].command
    assert "--comment-reply-cooldown-seconds" in specs[1].command
    assert specs[1].command[specs[1].command.index("--comment-reply-cooldown-seconds") + 1] == "3"
    assert "--avatar-speak-max-attempts" in specs[1].command
    assert specs[1].command[specs[1].command.index("--avatar-speak-max-attempts") + 1] == "4"
    assert "--avatar-speak-retry-delay-seconds" in specs[1].command
    assert specs[1].command[specs[1].command.index("--avatar-speak-retry-delay-seconds") + 1] == "2.5"
    assert "run_live_task_worker.py" in specs[2].command[1]
    assert "--base-url" in specs[2].command
    assert "http://127.0.0.1:8877" in specs[2].command
    assert "--interval-seconds" in specs[2].command
    assert "7" in specs[2].command
    assert "--deal-id" in specs[2].command
    assert "D002" in specs[2].command
    assert specs[3].command[0] == "C:/ffmpeg/bin/ffmpeg.exe"

    echomimic_config = Live247Config.from_mapping(
        {
            "AVATAR_MODE": "echomimic",
            "ECHOMIMIC_V3_SOURCE_IMAGE": "data/avatars/main_host/echomimic_host.jpg",
            "ECHOMIMIC_V3_SEED": "43",
        }
    )
    assert echomimic_config.avatar_port == 9002
    assert echomimic_config.avatar_source_url == "http://127.0.0.1:9002/avatar"
    assert echomimic_config.echomimic_source_image == "data/avatars/main_host/echomimic_host.jpg"
    echomimic_specs = build_service_specs(echomimic_config, PROJECT_ROOT)
    assert echomimic_specs[0].name == "avatar-echomimic"
    assert "run_echomimic_avatar_service.py" in echomimic_specs[0].command[1]
    assert "--source-image" in echomimic_specs[0].command
    assert str(PROJECT_ROOT / "data/avatars/main_host/echomimic_host.jpg") in echomimic_specs[0].command
    assert "--seed" in echomimic_specs[0].command
    assert "43" in echomimic_specs[0].command

    print("247 self-check passed")


if __name__ == "__main__":
    main()
