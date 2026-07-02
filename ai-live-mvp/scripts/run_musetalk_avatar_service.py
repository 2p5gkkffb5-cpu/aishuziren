from __future__ import annotations

import argparse
import html
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import uuid
import wave
import zipfile
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ROOT = PROJECT_ROOT / "output" / "musetalk_avatar"


@dataclass
class MuseTalkJob:
    job_id: str
    text: str
    deal_id: str
    audio_path: str = ""
    audio_duration_ms: int = 0
    audio_provider: str = ""
    created_at: float = field(default_factory=time.time)
    status: str = "queued"
    error: str = ""
    output_video: str = ""


class MuseTalkAvatarRuntime:
    def __init__(
        self,
        musetalk_dir: Path,
        python_executable: str,
        source_video: Path,
        avatar_id: str,
        host: str,
        port: int,
        batch_size: int,
        fps: int,
        gpu_id: int,
        prepare: bool,
    ) -> None:
        self.musetalk_dir = musetalk_dir
        self.python_executable = python_executable
        self.source_video = source_video
        self.avatar_id = avatar_id
        self.host = host
        self.port = port
        self.batch_size = batch_size
        self.fps = fps
        self.gpu_id = gpu_id
        self.prepare = prepare
        self.runtime_dir = RUNTIME_ROOT
        self.jobs_dir = self.runtime_dir / "jobs"
        self.media_dir = self.runtime_dir / "media"
        self.config_dir = self.runtime_dir / "configs"
        self.latest_video_path = self.media_dir / "latest.mp4"
        self.job_queue: queue.Queue[MuseTalkJob] = queue.Queue()
        self.jobs: dict[str, MuseTalkJob] = {}
        self.lock = threading.RLock()
        self.worker = threading.Thread(target=self._work_loop, daemon=True)
        self.started_at = time.time()
        self.latest_error = ""

    def start(self) -> None:
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.worker.start()

    def health(self) -> dict[str, object]:
        missing = self.missing_model_files()
        missing_python_modules = self.missing_python_modules()
        return {
            "ok": True,
            "ready": not missing and not missing_python_modules,
            "service": "musetalk-avatar",
            "musetalk_dir": str(self.musetalk_dir),
            "source_video": str(self.source_video),
            "python_executable": self.python_executable,
            "missing_model_files": [str(path) for path in missing],
            "missing_python_modules": missing_python_modules,
            "latest_error": self.latest_error,
            "uptime_seconds": round(time.time() - self.started_at, 2),
        }

    def status(self) -> dict[str, object]:
        with self.lock:
            latest_job = next(reversed(self.jobs.values()), None) if self.jobs else None
            return {
                **self.health(),
                "latest_video_url": "/media/latest.mp4" if self.latest_video_path.exists() else "",
                "queue_size": self.job_queue.qsize(),
                "latest_job": job_to_dict(latest_job) if latest_job else None,
                "jobs": [job_to_dict(job) for job in list(self.jobs.values())[-10:]],
            }

    def enqueue_speak(self, payload: dict[str, object]) -> dict[str, object]:
        text = str(payload.get("text", "")).strip()
        if not text:
            raise ValueError("text is required")
        job = MuseTalkJob(
            job_id=uuid.uuid4().hex[:12],
            text=text,
            deal_id=str(payload.get("deal_id", "")).strip(),
            audio_path=str(payload.get("audio_path", "")).strip(),
            audio_duration_ms=int(payload.get("audio_duration_ms") or 0),
            audio_provider=str(payload.get("audio_provider", "")).strip(),
        )
        with self.lock:
            self.jobs[job.job_id] = job
        self.job_queue.put(job)
        return {
            "ok": True,
            "accepted": True,
            "job_id": job.job_id,
            "status_url": f"http://{self.host}:{self.port}/api/jobs/{job.job_id}",
            "avatar_url": f"http://{self.host}:{self.port}/avatar",
        }

    def missing_model_files(self) -> list[Path]:
        required = [
            self.musetalk_dir / "models" / "musetalkV15" / "musetalk.json",
            self.musetalk_dir / "models" / "musetalkV15" / "unet.pth",
            self.musetalk_dir / "models" / "sd-vae" / "config.json",
            self.musetalk_dir / "models" / "sd-vae" / "diffusion_pytorch_model.bin",
            self.musetalk_dir / "models" / "whisper" / "config.json",
            self.musetalk_dir / "models" / "whisper" / "pytorch_model.bin",
            self.musetalk_dir / "models" / "whisper" / "preprocessor_config.json",
            self.musetalk_dir / "models" / "face-parse-bisent" / "79999_iter.pth",
            self.musetalk_dir / "models" / "face-parse-bisent" / "resnet18-5c106cde.pth",
        ]
        return [path for path in required if not path.exists()]

    def missing_python_modules(self) -> list[str]:
        modules = ["cv2", "torch", "omegaconf", "transformers", "librosa", "soundfile", "diffusers"]
        script = "import importlib; missing=[]\n"
        script += f"mods={modules!r}\n"
        script += "\n".join(
            [
                "for mod in mods:",
                "    try:",
                "        importlib.import_module(mod)",
                "    except Exception:",
                "        missing.append(mod)",
                "print(','.join(missing))",
            ]
        )
        try:
            result = subprocess.run(
                [self.python_executable, "-c", script],
                text=True,
                capture_output=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return [f"python-check-failed: {error}"]
        if result.returncode != 0:
            return [f"python-check-failed: {(result.stderr or result.stdout).strip()}"]
        output = result.stdout.strip()
        return [item for item in output.split(",") if item]

    def _work_loop(self) -> None:
        while True:
            job = self.job_queue.get()
            try:
                self._run_job(job)
            except Exception as error:  # noqa: BLE001 - service must stay alive for OBS.
                with self.lock:
                    job.status = "failed"
                    job.error = str(error)
                    self.latest_error = str(error)
            finally:
                self.job_queue.task_done()

    def _run_job(self, job: MuseTalkJob) -> None:
        with self.lock:
            job.status = "synthesizing-audio"
        job_dir = self.jobs_dir / job.job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        audio_path = self._prepare_audio(job, job_dir)

        missing = self.missing_model_files()
        if missing:
            raise RuntimeError("MuseTalk model files are missing: " + ", ".join(str(path) for path in missing[:5]))

        with self.lock:
            job.status = "running-musetalk"
        config_path = self._write_inference_config(job, audio_path)
        command = [
            self.python_executable,
            "scripts/realtime_inference.py",
            "--version",
            "v15",
            "--gpu_id",
            str(self.gpu_id),
            "--inference_config",
            str(config_path),
            "--batch_size",
            str(self.batch_size),
            "--fps",
            str(self.fps),
            "--unet_config",
            str(self.musetalk_dir / "models" / "musetalkV15" / "musetalk.json"),
            "--unet_model_path",
            str(self.musetalk_dir / "models" / "musetalkV15" / "unet.pth"),
            "--whisper_dir",
            str(self.musetalk_dir / "models" / "whisper"),
        ]
        result = subprocess.run(
            command,
            cwd=self.musetalk_dir,
            text=True,
            capture_output=True,
            timeout=900,
        )
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout or "MuseTalk failed").strip())

        output_video = self.musetalk_dir / "results" / "v15" / "avatars" / self.avatar_id / "vid_output" / f"{job.job_id}.mp4"
        if not output_video.exists():
            raise RuntimeError(f"MuseTalk output video was not created: {output_video}")

        shutil.copyfile(output_video, self.latest_video_path)
        with self.lock:
            job.status = "ready"
            job.output_video = str(output_video)
            job.error = ""
            self.latest_error = ""
            self.prepare = False

    def _write_inference_config(self, job: MuseTalkJob, audio_path: Path) -> Path:
        prepared_dir = self.musetalk_dir / "results" / "v15" / "avatars" / self.avatar_id
        preparation = self.prepare or not prepared_dir.exists()
        config_path = self.config_dir / f"{job.job_id}.yaml"
        config_path.write_text(
            "\n".join(
                [
                    f"{self.avatar_id}:",
                    f"  preparation: {'True' if preparation else 'False'}",
                    "  bbox_shift: 0",
                    f"  video_path: \"{yaml_path(self.source_video)}\"",
                    "  audio_clips:",
                    f"    {job.job_id}: \"{yaml_path(audio_path)}\"",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        return config_path

    def _prepare_audio(self, job: MuseTalkJob, job_dir: Path) -> Path:
        audio_path = job_dir / "speech.wav"
        if job.audio_path:
            source_path = Path(job.audio_path)
            if source_path.exists() and source_path.is_file():
                if source_path.resolve() != audio_path.resolve():
                    shutil.copyfile(source_path, audio_path)
                return audio_path
            with self.lock:
                job.error = f"audio_path not found, fallback to local TTS: {job.audio_path}"
        synthesize_windows_tts(job.text, audio_path)
        return audio_path


class MuseTalkAvatarHandler(BaseHTTPRequestHandler):
    runtime: MuseTalkAvatarRuntime

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/avatar"):
            self._send_html(render_avatar_page(self.runtime.status()))
        elif path in ("/api/health", "/health"):
            self._send_json(self.runtime.health())
        elif path == "/api/status":
            self._send_json(self.runtime.status())
        elif path.startswith("/api/jobs/"):
            job_id = path.rsplit("/", 1)[-1]
            job = self.runtime.jobs.get(job_id)
            if not job:
                self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            else:
                self._send_json(job_to_dict(job))
        elif path == "/media/latest.mp4":
            self._send_file(self.runtime.latest_video_path, "video/mp4")
        else:
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path not in ("/api/speak", "/speak"):
                self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
                return
            self._send_json(self.runtime.enqueue_speak(self._read_json()), HTTPStatus.ACCEPTED)
        except ValueError as error:
            self._send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)

    def log_message(self, format: str, *args: object) -> None:
        return

    def _read_json(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        payload = json.loads(raw or "{}")
        if not isinstance(payload, dict):
            raise ValueError("JSON payload must be an object.")
        return payload

    def _send_json(self, data: dict[str, object], status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, body: str) -> None:
        encoded = body.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _send_file(self, file_path: Path, content_type: str) -> None:
        if not file_path.exists():
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            return
        data = file_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


def synthesize_windows_tts(text: str, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ps_path = output_path.with_suffix(".ps1")
    ps_path.write_text(
        "\n".join(
            [
                "Add-Type -AssemblyName System.Speech",
                "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer",
                f"$synth.SetOutputToWaveFile('{powershell_single_quote(str(output_path))}')",
                f"$synth.Speak('{powershell_single_quote(text)}')",
                "$synth.Dispose()",
            ]
        ),
        encoding="utf-8-sig",
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0 or not output_path.exists():
        write_silence_wav(output_path, max(2.5, min(9.0, len(text) * 0.18)))


def write_silence_wav(output_path: Path, duration_seconds: float) -> None:
    sample_rate = 16000
    frames = int(sample_rate * duration_seconds)
    with wave.open(str(output_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"\x00\x00" * frames)


def render_avatar_page(status: dict[str, object]) -> str:
    latest_job = status.get("latest_job") or {}
    if not isinstance(latest_job, dict):
        latest_job = {}
    video_url = str(status.get("latest_video_url") or "")
    latest_error = html.escape(str(status.get("latest_error") or ""))
    state = html.escape(str(latest_job.get("status") or ("ready" if video_url else "waiting")))
    text = html.escape(str(latest_job.get("text") or "等待主控台播报"))
    missing = status.get("missing_model_files") or []
    missing_html = ""
    if missing:
        items = "".join(f"<li>{html.escape(str(item))}</li>" for item in missing[:8])
        missing_html = f"<div class=\"error\"><strong>MuseTalk 模型文件未就绪</strong><ul>{items}</ul></div>"
    video_html = (
        f"<video src=\"{html.escape(video_url)}?t={int(time.time())}\" autoplay muted loop playsinline></video>"
        if video_url
        else "<div class=\"placeholder\">MuseTalk Avatar</div>"
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>MuseTalk Avatar</title>
  <style>
    html, body {{ margin: 0; width: 100%; height: 100%; overflow: hidden; background: #05070a; }}
    body {{ color: #f8fafc; font-family: Arial, "Microsoft YaHei", sans-serif; }}
    main {{ position: relative; width: 100vw; height: 100vh; display: grid; place-items: center; background: #05070a; }}
    video {{ width: 100%; height: 100%; object-fit: contain; background: #05070a; }}
    .placeholder {{ display: grid; place-items: center; width: 100%; height: 100%; color: #facc15; font-size: clamp(28px, 5vw, 72px); background: linear-gradient(145deg, #0f172a, #111827); }}
    .caption {{ position: absolute; left: 24px; right: 24px; bottom: 24px; padding: 14px 16px; background: rgba(2, 6, 23, .72); border: 1px solid rgba(255,255,255,.16); border-radius: 8px; }}
    .caption strong {{ color: #facc15; }}
    .caption p {{ margin: 8px 0 0; line-height: 1.45; }}
    .error {{ position: absolute; left: 24px; top: 24px; max-width: 760px; padding: 14px 16px; background: rgba(127, 29, 29, .82); border: 1px solid rgba(254,202,202,.45); border-radius: 8px; }}
    .error ul {{ margin: 8px 0 0; padding-left: 18px; }}
  </style>
</head>
<body>
  <main>
    {video_html}
    {missing_html}
    <section class="caption">
      <strong>{state}</strong>
      <p>{text}</p>
      <p>{latest_error}</p>
    </section>
  </main>
  <script>setTimeout(() => location.reload(), 1500)</script>
</body>
</html>"""


def job_to_dict(job: MuseTalkJob | None) -> dict[str, object] | None:
    if job is None:
        return None
    return {
        "job_id": job.job_id,
        "text": job.text,
        "deal_id": job.deal_id,
        "audio_path": job.audio_path,
        "audio_duration_ms": job.audio_duration_ms,
        "audio_provider": job.audio_provider,
        "status": job.status,
        "error": job.error,
        "output_video": job.output_video,
        "created_at": job.created_at,
    }


def powershell_single_quote(value: str) -> str:
    return value.replace("'", "''")


def yaml_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/")


def detect_musetalk_dir(explicit_dir: str, explicit_zip: str) -> Path:
    if explicit_dir:
        return Path(explicit_dir).resolve()

    candidates = [
        PROJECT_ROOT / ".runtime" / "MuseTalk-main",
        Path.home() / "Downloads" / "MuseTalk-main",
    ]
    for candidate in candidates:
        if (candidate / "scripts" / "realtime_inference.py").exists():
            return candidate.resolve()

    zip_candidates = [Path(explicit_zip)] if explicit_zip else [Path.home() / "Downloads" / "MuseTalk-main.zip"]
    for zip_candidate in zip_candidates:
        if zip_candidate.exists():
            extract_root = PROJECT_ROOT / ".runtime"
            extract_root.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_candidate) as archive:
                archive.extractall(extract_root)
            extracted = extract_root / "MuseTalk-main"
            if (extracted / "scripts" / "realtime_inference.py").exists():
                return extracted.resolve()

    raise FileNotFoundError("MuseTalk directory was not found. Pass --musetalk-dir or --musetalk-zip.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a MuseTalk-backed avatar service for ai-live-mvp.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9001)
    parser.add_argument("--musetalk-dir", default=os.environ.get("MUSETALK_DIR", ""))
    parser.add_argument("--musetalk-zip", default=os.environ.get("MUSETALK_ZIP", ""))
    parser.add_argument("--python-executable", default=os.environ.get("MUSETALK_PYTHON", sys.executable))
    parser.add_argument("--source-video", default="")
    parser.add_argument("--avatar-id", default="live_avatar")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--fps", type=int, default=25)
    parser.add_argument("--gpu-id", type=int, default=0)
    parser.add_argument("--prepare", action="store_true", help="Force MuseTalk avatar preparation on the first job.")
    args = parser.parse_args()

    musetalk_dir = detect_musetalk_dir(args.musetalk_dir, args.musetalk_zip)
    source_video = Path(args.source_video).resolve() if args.source_video else musetalk_dir / "data" / "video" / "yongen.mp4"
    runtime = MuseTalkAvatarRuntime(
        musetalk_dir=musetalk_dir,
        python_executable=args.python_executable,
        source_video=source_video,
        avatar_id=args.avatar_id,
        host=args.host,
        port=args.port,
        batch_size=args.batch_size,
        fps=args.fps,
        gpu_id=args.gpu_id,
        prepare=args.prepare,
    )
    runtime.start()

    class Handler(MuseTalkAvatarHandler):
        pass

    Handler.runtime = runtime
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"MuseTalk dir:      {musetalk_dir}")
    print(f"Avatar page:       http://{args.host}:{args.port}/avatar")
    print(f"Speak endpoint:    http://{args.host}:{args.port}/api/speak")
    print(f"Health endpoint:   http://{args.host}:{args.port}/api/health")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nMuseTalk avatar service stopped.")


if __name__ == "__main__":
    main()
