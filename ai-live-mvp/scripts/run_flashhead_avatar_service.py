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
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ROOT = PROJECT_ROOT / "output" / "flashhead_avatar"
DEFAULT_FLASHHEAD_DIR = PROJECT_ROOT / ".runtime" / "SoulX-FlashHead"
DEFAULT_CKPT_DIR = DEFAULT_FLASHHEAD_DIR / "models" / "SoulX-FlashHead-1_3B"
DEFAULT_WAV2VEC_DIR = DEFAULT_FLASHHEAD_DIR / "models" / "wav2vec2-base-960h"


@dataclass
class FlashHeadJob:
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
    log_path: str = ""
    seed: int = 42


class FlashHeadAvatarRuntime:
    def __init__(
        self,
        flashhead_dir: Path,
        ckpt_dir: Path,
        wav2vec_dir: Path,
        python_executable: Path,
        source_image: Path,
        host: str,
        port: int,
        model_type: str = "lite",
        audio_encode_mode: str = "stream",
        seed: int = 42,
        use_face_crop: bool = False,
        auto_generate: bool = True,
    ) -> None:
        self.flashhead_dir = flashhead_dir
        self.ckpt_dir = ckpt_dir
        self.wav2vec_dir = wav2vec_dir
        self.python_executable = python_executable
        self.source_image = source_image
        self.host = host
        self.port = port
        self.model_type = model_type
        self.audio_encode_mode = audio_encode_mode
        self.seed = seed
        self.use_face_crop = use_face_crop
        self.auto_generate = auto_generate
        self.runtime_dir = RUNTIME_ROOT
        self.jobs_dir = self.runtime_dir / "jobs"
        self.media_dir = self.runtime_dir / "media"
        self.latest_video_path = self.media_dir / "latest.mp4"
        self.job_queue: queue.Queue[FlashHeadJob] = queue.Queue()
        self.jobs: dict[str, FlashHeadJob] = {}
        self.lock = threading.RLock()
        self.worker = threading.Thread(target=self._work_loop, daemon=True)
        self.started_at = time.time()
        self.latest_error = ""

    def start(self) -> None:
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        if self.auto_generate:
            self.worker.start()

    def health(self) -> dict[str, object]:
        missing = self.missing_required_paths()
        return {
            "ok": True,
            "ready": not missing,
            "service": "flashhead-avatar",
            "generation_enabled": self.auto_generate,
            "flashhead_dir": str(self.flashhead_dir),
            "ckpt_dir": str(self.ckpt_dir),
            "wav2vec_dir": str(self.wav2vec_dir),
            "python_executable": str(self.python_executable),
            "source_image": str(self.source_image),
            "model_type": self.model_type,
            "audio_encode_mode": self.audio_encode_mode,
            "use_face_crop": self.use_face_crop,
            "missing_required_paths": [str(path) for path in missing],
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
        seed = int(payload.get("seed") or self.seed)
        job = FlashHeadJob(
            job_id=uuid.uuid4().hex[:12],
            text=text,
            deal_id=str(payload.get("deal_id", "")).strip(),
            audio_path=str(payload.get("audio_path", "")).strip(),
            audio_duration_ms=int(payload.get("audio_duration_ms") or 0),
            audio_provider=str(payload.get("audio_provider", "")).strip(),
            seed=seed,
        )
        with self.lock:
            self.jobs[job.job_id] = job
        if self.auto_generate:
            self.job_queue.put(job)
        else:
            with self.lock:
                job.status = "accepted-dry-run"
        return {
            "ok": True,
            "accepted": True,
            "job_id": job.job_id,
            "status_url": f"http://{self.host}:{self.port}/api/jobs/{job.job_id}",
            "avatar_url": f"http://{self.host}:{self.port}/avatar",
        }

    def missing_required_paths(self) -> list[Path]:
        required = [
            self.flashhead_dir / "generate_video.py",
            self.flashhead_dir / "flash_head",
            self.ckpt_dir,
            self.wav2vec_dir,
            self.python_executable,
            self.source_image,
        ]
        return [path for path in required if not path.exists()]

    def _work_loop(self) -> None:
        while True:
            job = self.job_queue.get()
            try:
                self._run_job(job)
            except Exception as error:  # noqa: BLE001 - service must keep serving status pages.
                with self.lock:
                    job.status = "failed"
                    job.error = str(error)
                    self.latest_error = str(error)
            finally:
                self.job_queue.task_done()

    def _run_job(self, job: FlashHeadJob) -> None:
        missing = self.missing_required_paths()
        if missing:
            raise RuntimeError("SoulX-FlashHead required paths are missing: " + ", ".join(str(path) for path in missing))

        with self.lock:
            job.status = "preparing-audio"
        job_dir = self.jobs_dir / job.job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        log_path = job_dir / "process.log"
        output_path = job_dir / "output.mp4"
        with self.lock:
            job.log_path = str(log_path)
        audio_path = self._prepare_audio(job, job_dir)

        with self.lock:
            job.status = "running-flashhead"
        command = build_flashhead_command(
            python_executable=self.python_executable,
            flashhead_dir=self.flashhead_dir,
            ckpt_dir=self.ckpt_dir,
            wav2vec_dir=self.wav2vec_dir,
            source_image=self.source_image,
            audio_path=audio_path,
            output_path=output_path,
            model_type=self.model_type,
            audio_encode_mode=self.audio_encode_mode,
            seed=job.seed,
            use_face_crop=self.use_face_crop,
        )
        log_path.write_text("command: " + " ".join(command) + "\n\n", encoding="utf-8")
        with log_path.open("a", encoding="utf-8", errors="replace") as log_file:
            process = subprocess.Popen(
                command,
                cwd=self.flashhead_dir,
                text=True,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
            try:
                return_code = process.wait(timeout=1800)
            except subprocess.TimeoutExpired as error:
                process.kill()
                raise RuntimeError(f"SoulX-FlashHead generation timed out after 1800s. See log: {log_path}") from error
        if return_code != 0:
            raise RuntimeError(read_log_tail(log_path) or f"SoulX-FlashHead generation failed. See log: {log_path}")
        if not output_path.exists():
            raise RuntimeError(f"SoulX-FlashHead output video was not created: {output_path}. See log: {log_path}")

        shutil.copyfile(output_path, self.latest_video_path)
        with self.lock:
            job.status = "ready"
            job.output_video = str(output_path)
            job.error = ""
            self.latest_error = ""

    def _prepare_audio(self, job: FlashHeadJob, job_dir: Path) -> Path:
        audio_path = job_dir / "speech.wav"
        if job.audio_path:
            source_path = resolve_project_path(job.audio_path)
            if source_path.exists() and source_path.is_file():
                if source_path.resolve() != audio_path.resolve():
                    shutil.copyfile(source_path, audio_path)
                return audio_path
            with self.lock:
                job.error = f"audio_path not found, fallback to local silence wav: {job.audio_path}"
        write_silence_wav(audio_path, max(2.5, min(9.0, len(job.text) * 0.18)))
        return audio_path


class FlashHeadAvatarHandler(BaseHTTPRequestHandler):
    runtime: FlashHeadAvatarRuntime

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/avatar"):
            self._send_html(render_avatar_page(self.runtime.status()))
        elif path in ("/api/health", "/health"):
            self._send_json(self.runtime.health())
        elif path == "/api/status":
            self._send_json(self.runtime.status())
        elif path.startswith("/api/jobs/"):
            if path.endswith("/log"):
                job_id = path.split("/")[-2]
                job = self.runtime.jobs.get(job_id)
                if not job or not job.log_path:
                    self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
                else:
                    self._send_text(read_log_tail(Path(job.log_path), max_lines=200))
                return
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

    def _send_text(self, body: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        encoded = body.encode("utf-8", errors="replace")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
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


def build_flashhead_command(
    *,
    python_executable: Path,
    flashhead_dir: Path,
    ckpt_dir: Path,
    wav2vec_dir: Path,
    source_image: Path,
    audio_path: Path,
    output_path: Path,
    model_type: str,
    audio_encode_mode: str,
    seed: int,
    use_face_crop: bool,
) -> list[str]:
    command = [
        str(python_executable),
        str(flashhead_dir / "generate_video.py"),
        "--ckpt_dir",
        str(ckpt_dir),
        "--wav2vec_dir",
        str(wav2vec_dir),
        "--model_type",
        model_type,
        "--cond_image",
        str(source_image),
        "--audio_path",
        str(audio_path),
        "--audio_encode_mode",
        audio_encode_mode,
        "--base_seed",
        str(seed),
        "--save_file",
        str(output_path),
    ]
    if use_face_crop:
        command.extend(["--use_face_crop", "True"])
    return command


def detect_flashhead_dir(explicit_dir: str) -> Path:
    candidates = [Path(explicit_dir)] if explicit_dir else [
        DEFAULT_FLASHHEAD_DIR,
        Path.home() / "Downloads" / "SoulX-FlashHead",
    ]
    for candidate in candidates:
        if (candidate / "generate_video.py").exists() and (candidate / "flash_head").exists():
            return candidate.resolve()
    raise FileNotFoundError("SoulX-FlashHead directory was not found. Pass --flashhead-dir or set FLASHHEAD_DIR.")


def detect_ckpt_dir(explicit_dir: str, flashhead_dir: Path) -> Path:
    if explicit_dir:
        return Path(explicit_dir).resolve()
    candidates = [flashhead_dir / "models" / "SoulX-FlashHead-1_3B", DEFAULT_CKPT_DIR]
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    return candidates[0].resolve()


def detect_wav2vec_dir(explicit_dir: str, flashhead_dir: Path) -> Path:
    if explicit_dir:
        return Path(explicit_dir).resolve()
    candidates = [flashhead_dir / "models" / "wav2vec2-base-960h", DEFAULT_WAV2VEC_DIR]
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    return candidates[0].resolve()


def detect_python_executable(explicit_python: str, flashhead_dir: Path) -> Path:
    candidates = [Path(explicit_python)] if explicit_python else [
        flashhead_dir / ".venv" / "Scripts" / "python.exe",
        flashhead_dir / ".venv" / "bin" / "python",
        Path(sys.executable),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    raise FileNotFoundError("SoulX-FlashHead Python executable was not found. Pass --python-executable.")


def write_silence_wav(output_path: Path, duration_seconds: float) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = 16000
    frames = int(sample_rate * duration_seconds)
    with wave.open(str(output_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"\x00\x00" * frames)


def read_log_tail(path: Path, max_lines: int = 80) -> str:
    if not path.exists():
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(lines[-max_lines:])


def resolve_project_path(raw_path: str) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path


def render_avatar_page(status: dict[str, object]) -> str:
    latest_job = status.get("latest_job") or {}
    if not isinstance(latest_job, dict):
        latest_job = {}
    video_url = str(status.get("latest_video_url") or "")
    latest_error = html.escape(str(status.get("latest_error") or ""))
    state = html.escape(str(latest_job.get("status") or ("ready" if video_url else "waiting")))
    text = html.escape(str(latest_job.get("text") or "Waiting for live script."))
    missing = status.get("missing_required_paths") or []
    missing_html = ""
    if missing:
        items = "".join(f"<li>{html.escape(str(item))}</li>" for item in missing[:8])
        missing_html = f"<div class=\"error\"><strong>Missing SoulX-FlashHead paths</strong><ul>{items}</ul></div>"
    video_html = (
        f"<video src=\"{html.escape(video_url)}?t={int(time.time())}\" autoplay muted loop playsinline></video>"
        if video_url
        else "<div class=\"placeholder\">SoulX-FlashHead Avatar</div>"
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>SoulX-FlashHead Avatar</title>
  <style>
    html, body {{ margin: 0; width: 100%; height: 100%; overflow: hidden; background: #05070a; }}
    body {{ color: #f8fafc; font-family: Arial, sans-serif; }}
    main {{ position: relative; width: 100vw; height: 100vh; display: grid; place-items: center; background: #05070a; }}
    video {{ width: 100%; height: 100%; object-fit: contain; background: #05070a; }}
    .placeholder {{ display: grid; place-items: center; width: 100%; height: 100%; color: #86efac; font-size: clamp(28px, 5vw, 72px); background: linear-gradient(145deg, #111827, #0f172a); }}
    .caption {{ position: absolute; left: 24px; right: 24px; bottom: 24px; padding: 14px 16px; background: rgba(2, 6, 23, .72); border: 1px solid rgba(255,255,255,.16); border-radius: 8px; }}
    .caption strong {{ color: #86efac; }}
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


def job_to_dict(job: FlashHeadJob | None) -> dict[str, object] | None:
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
        "log_path": job.log_path,
        "log_url": f"/api/jobs/{job.job_id}/log" if job.log_path else "",
        "created_at": job.created_at,
        "seed": job.seed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a SoulX-FlashHead-backed avatar service for ai-live-mvp.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9003)
    parser.add_argument("--flashhead-dir", default=os.environ.get("FLASHHEAD_DIR", ""))
    parser.add_argument("--ckpt-dir", default=os.environ.get("FLASHHEAD_CKPT_DIR", ""))
    parser.add_argument("--wav2vec-dir", default=os.environ.get("FLASHHEAD_WAV2VEC_DIR", ""))
    parser.add_argument("--python-executable", default=os.environ.get("FLASHHEAD_PYTHON", ""))
    parser.add_argument("--source-image", default=os.environ.get("FLASHHEAD_SOURCE_IMAGE", ""))
    parser.add_argument("--model-type", choices=["lite", "pro"], default=os.environ.get("FLASHHEAD_MODEL_TYPE", "lite"))
    parser.add_argument("--audio-encode-mode", choices=["stream", "once"], default=os.environ.get("FLASHHEAD_AUDIO_ENCODE_MODE", "stream"))
    parser.add_argument("--seed", type=int, default=int(os.environ.get("FLASHHEAD_SEED", "42") or "42"))
    parser.add_argument("--use-face-crop", action="store_true", default=os.environ.get("FLASHHEAD_USE_FACE_CROP", "").lower() in {"1", "true", "yes", "on"})
    parser.add_argument("--dry-run", action="store_true", help="Serve health/status without running GPU generation jobs.")
    args = parser.parse_args()

    flashhead_dir = detect_flashhead_dir(args.flashhead_dir)
    ckpt_dir = detect_ckpt_dir(args.ckpt_dir, flashhead_dir)
    wav2vec_dir = detect_wav2vec_dir(args.wav2vec_dir, flashhead_dir)
    python_executable = detect_python_executable(args.python_executable, flashhead_dir)
    source_image = resolve_project_path(args.source_image) if args.source_image else PROJECT_ROOT / "data" / "avatars" / "main_host" / "4shitu.png"

    runtime = FlashHeadAvatarRuntime(
        flashhead_dir=flashhead_dir,
        ckpt_dir=ckpt_dir,
        wav2vec_dir=wav2vec_dir,
        python_executable=python_executable,
        source_image=source_image,
        host=args.host,
        port=args.port,
        model_type=args.model_type,
        audio_encode_mode=args.audio_encode_mode,
        seed=args.seed,
        use_face_crop=args.use_face_crop,
        auto_generate=not args.dry_run,
    )
    runtime.start()

    class Handler(FlashHeadAvatarHandler):
        pass

    Handler.runtime = runtime
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"SoulX-FlashHead dir: {flashhead_dir}")
    print(f"Checkpoint dir:      {ckpt_dir}")
    print(f"Wav2Vec dir:         {wav2vec_dir}")
    print(f"Python:              {python_executable}")
    print(f"Avatar page:         http://{args.host}:{args.port}/avatar")
    print(f"Speak endpoint:      http://{args.host}:{args.port}/api/speak")
    print(f"Health endpoint:     http://{args.host}:{args.port}/api/health")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nSoulX-FlashHead avatar service stopped.")


if __name__ == "__main__":
    main()
