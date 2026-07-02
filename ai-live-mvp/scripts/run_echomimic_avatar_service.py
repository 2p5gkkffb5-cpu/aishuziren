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
RUNTIME_ROOT = PROJECT_ROOT / "output" / "echomimic_avatar"
OVERLAY_ROOT = PROJECT_ROOT / ".runtime" / "echomimic_v3_overlay"

DEFAULT_ECHOMIMIC_DIR = Path(
    r"D:\BaiduNetdiskDownload\echomimic_v3\echomimic_v3-250812\echomimic_v3"
)
DEFAULT_MODELS_DIR = Path(r"D:\BaiduNetdiskDownload\echomimic_v3\models-250810\models")


@dataclass
class EchoMimicJob:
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
    prompt: str = ""
    seed: int = -1
    log_path: str = ""


class EchoMimicAvatarRuntime:
    def __init__(
        self,
        echomimic_dir: Path,
        models_dir: Path,
        python_executable: Path,
        source_image: Path,
        host: str,
        port: int,
        prompt: str = "",
        negative_prompt: str = "",
        seed: int = -1,
        auto_generate: bool = True,
    ) -> None:
        self.echomimic_dir = echomimic_dir
        self.models_dir = models_dir
        self.python_executable = python_executable
        self.source_image = source_image
        self.host = host
        self.port = port
        self.prompt = prompt
        self.negative_prompt = negative_prompt or (
            "Gesture is bad. Gesture is unclear. Strange and twisted hands. "
            "Bad hands. Bad fingers. Unclear and blurry hands."
        )
        self.seed = seed
        self.auto_generate = auto_generate
        self.runtime_dir = RUNTIME_ROOT
        self.jobs_dir = self.runtime_dir / "jobs"
        self.media_dir = self.runtime_dir / "media"
        self.latest_video_path = self.media_dir / "latest.mp4"
        self.job_queue: queue.Queue[EchoMimicJob] = queue.Queue()
        self.jobs: dict[str, EchoMimicJob] = {}
        self.lock = threading.RLock()
        self.worker = threading.Thread(target=self._work_loop, daemon=True)
        self.started_at = time.time()
        self.latest_error = ""

    def start(self) -> None:
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        if self.auto_generate:
            self.prepare_overlay()
            self.worker.start()

    def health(self) -> dict[str, object]:
        missing = self.missing_required_paths()
        return {
            "ok": True,
            "ready": not missing,
            "service": "echomimic-avatar",
            "generation_enabled": self.auto_generate,
            "echomimic_dir": str(self.echomimic_dir),
            "models_dir": str(self.models_dir),
            "python_executable": str(self.python_executable),
            "source_image": str(self.source_image),
            "overlay_dir": str(OVERLAY_ROOT),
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
        job = EchoMimicJob(
            job_id=uuid.uuid4().hex[:12],
            text=text,
            deal_id=str(payload.get("deal_id", "")).strip(),
            audio_path=str(payload.get("audio_path", "")).strip(),
            audio_duration_ms=int(payload.get("audio_duration_ms") or 0),
            audio_provider=str(payload.get("audio_provider", "")).strip(),
            prompt=str(payload.get("prompt", "")).strip() or self.prompt,
            seed=int(payload.get("seed") or self.seed),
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
            self.echomimic_dir / "app.py",
            self.echomimic_dir / "config" / "config.yaml",
            self.echomimic_dir / "src",
            self.models_dir / "Wan2.1-Fun-1.3B-InP",
            self.models_dir / "wav2vec2-base-960h",
            self.models_dir / "transformer-mmgp.safetensors",
            self.python_executable,
            self.source_image,
        ]
        return [path for path in required if not path.exists()]

    def prepare_overlay(self) -> Path:
        missing = self.missing_required_paths()
        if missing:
            raise FileNotFoundError("EchoMimic required paths are missing: " + ", ".join(str(path) for path in missing))

        OVERLAY_ROOT.mkdir(parents=True, exist_ok=True)
        patched_app = (self.echomimic_dir / "app.py").read_text(encoding="utf-8")
        patched_app = patched_app.replace(
            'self.model_name = "models/Wan2.1-Fun-V1.1-1.3B-InP"',
            'self.model_name = "models/Wan2.1-Fun-1.3B-InP"',
        )
        patched_app = patched_app.replace(
            'self.transformer_path = "models/transformer/diffusion_pytorch_model.safetensors"',
            'self.transformer_path = "models/transformer-mmgp.safetensors"',
        )
        (OVERLAY_ROOT / "app.py").write_text(patched_app, encoding="utf-8")

        for name in ("config", "src", "pyarmor_runtime_000000", "asset", "datasets"):
            ensure_dir_link(self.echomimic_dir / name, OVERLAY_ROOT / name)
        ensure_file_link(
            self.models_dir / "transformer-mmgp.safetensors",
            self.models_dir / "Wan2.1-Fun-1.3B-InP" / "diffusion_pytorch_model.safetensors",
        )
        ensure_dir_link(self.models_dir, OVERLAY_ROOT / "models")
        return OVERLAY_ROOT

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

    def _run_job(self, job: EchoMimicJob) -> None:
        with self.lock:
            job.status = "preparing-audio"
        job_dir = self.jobs_dir / job.job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        log_path = job_dir / "process.log"
        with self.lock:
            job.log_path = str(log_path)
        audio_path = self._prepare_audio(job, job_dir)

        with self.lock:
            job.status = "running-echomimic"
        output_path = job_dir / "output.mp4"
        command = [
            str(self.python_executable),
            str(PROJECT_ROOT / "scripts" / "run_echomimic_generate.py"),
            "--overlay-dir",
            str(self.prepare_overlay()),
            "--image",
            str(self.source_image),
            "--audio",
            str(audio_path),
            "--prompt",
            job.prompt,
            "--negative-prompt",
            self.negative_prompt,
            "--seed",
            str(job.seed),
            "--output",
            str(output_path),
        ]
        log_path.write_text("command: " + " ".join(command) + "\n\n", encoding="utf-8")
        with log_path.open("a", encoding="utf-8", errors="replace") as log_file:
            process = subprocess.Popen(
                command,
                cwd=PROJECT_ROOT,
                text=True,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
            try:
                return_code = process.wait(timeout=1800)
            except subprocess.TimeoutExpired as error:
                process.kill()
                raise RuntimeError(f"EchoMimic generation timed out after 1800s. See log: {log_path}") from error
        if return_code != 0:
            raise RuntimeError(read_log_tail(log_path) or f"EchoMimic generation failed. See log: {log_path}")
        validate_echomimic_log(log_path)
        if not output_path.exists():
            raise RuntimeError(f"EchoMimic output video was not created: {output_path}. See log: {log_path}")

        shutil.copyfile(output_path, self.latest_video_path)
        with self.lock:
            job.status = "ready"
            job.output_video = str(output_path)
            job.error = ""
            self.latest_error = ""

    def _prepare_audio(self, job: EchoMimicJob, job_dir: Path) -> Path:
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


class EchoMimicAvatarHandler(BaseHTTPRequestHandler):
    runtime: EchoMimicAvatarRuntime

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


def detect_echomimic_dir(explicit_dir: str) -> Path:
    candidates = [Path(explicit_dir)] if explicit_dir else [DEFAULT_ECHOMIMIC_DIR, PROJECT_ROOT / ".runtime" / "echomimic_v3"]
    for candidate in candidates:
        if (candidate / "app.py").exists() and (candidate / "src").exists():
            return candidate.resolve()
    raise FileNotFoundError("EchoMimicV3 directory was not found. Pass --echomimic-dir or set ECHOMIMIC_V3_DIR.")


def detect_models_dir(explicit_dir: str) -> Path:
    candidates = [Path(explicit_dir)] if explicit_dir else [DEFAULT_MODELS_DIR, DEFAULT_ECHOMIMIC_DIR / "models"]
    for candidate in candidates:
        if (candidate / "Wan2.1-Fun-1.3B-InP").exists() and (candidate / "wav2vec2-base-960h").exists():
            return candidate.resolve()
    raise FileNotFoundError("EchoMimicV3 models directory was not found. Pass --models-dir or set ECHOMIMIC_V3_MODELS_DIR.")


def detect_python_executable(explicit_python: str, echomimic_dir: Path) -> Path:
    candidates = [Path(explicit_python)] if explicit_python else [echomimic_dir / ".glut" / "python.exe", Path(sys.executable)]
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    raise FileNotFoundError("EchoMimicV3 Python executable was not found. Pass --python-executable.")


def ensure_dir_link(target: Path, link_path: Path) -> None:
    if link_path.exists():
        return
    link_path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target)],
            text=True,
            capture_output=True,
        )
        if result.returncode == 0:
            return
    try:
        os.symlink(target, link_path, target_is_directory=True)
    except OSError as error:
        raise RuntimeError(f"Unable to create directory link {link_path} -> {target}: {error}") from error


def ensure_file_link(target: Path, link_path: Path) -> None:
    if link_path.exists():
        return
    link_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(target, link_path)
        return
    except OSError:
        pass
    try:
        os.symlink(target, link_path)
    except OSError as error:
        raise RuntimeError(f"Unable to create file link {link_path} -> {target}: {error}") from error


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


def validate_echomimic_log(path: Path) -> None:
    text = path.read_text(encoding="utf-8", errors="replace")
    if "Size don't match, skip" in text and "### missing keys:" in text:
        raise RuntimeError(
            "EchoMimic transformer weights were not loaded correctly. "
            "The downloaded transformer-mmgp.safetensors appears to be a quantized/MMGP package, "
            "but app.py expects normal diffusion_pytorch_model.safetensors weights. "
            "Use the bundled glut.py launcher or replace models/Wan2.1-Fun-1.3B-InP/"
            "diffusion_pytorch_model.safetensors with the official non-MMGP EchoMimicV3 transformer weights. "
            f"See log: {path}"
        )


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
        missing_html = f"<div class=\"error\"><strong>Missing EchoMimic paths</strong><ul>{items}</ul></div>"
    video_html = (
        f"<video src=\"{html.escape(video_url)}?t={int(time.time())}\" autoplay muted loop playsinline></video>"
        if video_url
        else "<div class=\"placeholder\">EchoMimicV3 Avatar</div>"
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>EchoMimicV3 Avatar</title>
  <style>
    html, body {{ margin: 0; width: 100%; height: 100%; overflow: hidden; background: #05070a; }}
    body {{ color: #f8fafc; font-family: Arial, sans-serif; }}
    main {{ position: relative; width: 100vw; height: 100vh; display: grid; place-items: center; background: #05070a; }}
    video {{ width: 100%; height: 100%; object-fit: contain; background: #05070a; }}
    .placeholder {{ display: grid; place-items: center; width: 100%; height: 100%; color: #67e8f9; font-size: clamp(28px, 5vw, 72px); background: linear-gradient(145deg, #111827, #0f172a); }}
    .caption {{ position: absolute; left: 24px; right: 24px; bottom: 24px; padding: 14px 16px; background: rgba(2, 6, 23, .72); border: 1px solid rgba(255,255,255,.16); border-radius: 8px; }}
    .caption strong {{ color: #67e8f9; }}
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


def job_to_dict(job: EchoMimicJob | None) -> dict[str, object] | None:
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
    parser = argparse.ArgumentParser(description="Run an EchoMimicV3-backed avatar service for ai-live-mvp.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9002)
    parser.add_argument("--echomimic-dir", default=os.environ.get("ECHOMIMIC_V3_DIR", ""))
    parser.add_argument("--models-dir", default=os.environ.get("ECHOMIMIC_V3_MODELS_DIR", ""))
    parser.add_argument("--python-executable", default=os.environ.get("ECHOMIMIC_V3_PYTHON", ""))
    parser.add_argument("--source-image", default=os.environ.get("ECHOMIMIC_V3_SOURCE_IMAGE", ""))
    parser.add_argument("--prompt", default=os.environ.get("ECHOMIMIC_V3_PROMPT", ""))
    parser.add_argument("--negative-prompt", default=os.environ.get("ECHOMIMIC_V3_NEGATIVE_PROMPT", ""))
    parser.add_argument("--seed", type=int, default=int(os.environ.get("ECHOMIMIC_V3_SEED", "-1") or "-1"))
    parser.add_argument("--dry-run", action="store_true", help="Serve health/status without running GPU generation jobs.")
    args = parser.parse_args()

    echomimic_dir = detect_echomimic_dir(args.echomimic_dir)
    models_dir = detect_models_dir(args.models_dir)
    python_executable = detect_python_executable(args.python_executable, echomimic_dir)
    source_image = Path(args.source_image).resolve() if args.source_image else PROJECT_ROOT / "data" / "avatars" / "main_host" / "4shitu.png"

    runtime = EchoMimicAvatarRuntime(
        echomimic_dir=echomimic_dir,
        models_dir=models_dir,
        python_executable=python_executable,
        source_image=source_image,
        host=args.host,
        port=args.port,
        prompt=args.prompt,
        negative_prompt=args.negative_prompt,
        seed=args.seed,
        auto_generate=not args.dry_run,
    )
    runtime.start()

    class Handler(EchoMimicAvatarHandler):
        pass

    Handler.runtime = runtime
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"EchoMimic dir:     {echomimic_dir}")
    print(f"Models dir:        {models_dir}")
    print(f"Python:            {python_executable}")
    print(f"Avatar page:       http://{args.host}:{args.port}/avatar")
    print(f"Speak endpoint:    http://{args.host}:{args.port}/api/speak")
    print(f"Health endpoint:   http://{args.host}:{args.port}/api/health")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nEchoMimic avatar service stopped.")


if __name__ == "__main__":
    main()
