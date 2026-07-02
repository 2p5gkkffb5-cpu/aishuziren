from __future__ import annotations

import argparse
import html
import json
import sys
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


class MockAvatarState:
    def __init__(self) -> None:
        self.current_text = "Avatar service ready."
        self.deal_id = ""
        self.merchant_name = ""
        self.title = ""
        self.audio_path = ""
        self.audio_duration_ms = 0
        self.audio_provider = ""
        self.speaking = False
        self.updated_at = time.time()

    def speak(self, payload: dict[str, object]) -> dict[str, object]:
        deal = payload.get("deal")
        if not isinstance(deal, dict):
            deal = {}
        self.current_text = str(payload.get("text", "")).strip() or "..."
        self.deal_id = str(payload.get("deal_id", ""))
        self.merchant_name = str(deal.get("merchant_name", ""))
        self.title = str(deal.get("title", ""))
        self.audio_path = str(payload.get("audio_path", ""))
        self.audio_duration_ms = int(payload.get("audio_duration_ms") or 0)
        self.audio_provider = str(payload.get("audio_provider", ""))
        self.speaking = True
        self.updated_at = time.time()
        return self.to_dict()

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": True,
            "current_text": self.current_text,
            "deal_id": self.deal_id,
            "merchant_name": self.merchant_name,
            "title": self.title,
            "audio_path": self.audio_path,
            "audio_duration_ms": self.audio_duration_ms,
            "audio_provider": self.audio_provider,
            "speaking": self.speaking,
            "updated_at": self.updated_at,
        }


class MockAvatarHandler(BaseHTTPRequestHandler):
    state = MockAvatarState()

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/avatar"):
            self._send_html(render_avatar_page(self.state.to_dict()))
        elif path in ("/api/health", "/health"):
            self._send_json({"ok": True, "service": "mock-avatar"})
        elif path == "/api/status":
            self._send_json(self.state.to_dict())
        else:
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path not in ("/api/speak", "/speak"):
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            return
        payload = self._read_json()
        self._send_json(self.state.speak(payload))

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


def render_avatar_page(status: dict[str, object]) -> str:
    text = html.escape(str(status.get("current_text") or ""))
    merchant = html.escape(str(status.get("merchant_name") or "Mock Avatar"))
    title = html.escape(str(status.get("title") or "Waiting for speak command"))
    audio_line = html.escape(
        f"{status.get('audio_provider') or '-'} / {status.get('audio_duration_ms') or 0}ms / {status.get('audio_path') or '-'}"
    )
    updated_at = html.escape(str(round(float(status.get("updated_at") or time.time()), 2)))
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Mock Avatar</title>
  <style>
    html, body {{ margin: 0; width: 100%; height: 100%; overflow: hidden; }}
    body {{ display: grid; place-items: center; background: #071016; color: #f8fafc; font-family: Arial, sans-serif; }}
    .stage {{ position: relative; width: 100vw; height: 100vh; display: grid; place-items: center; background: radial-gradient(circle at 50% 18%, #243647 0, #071016 44%, #020617 100%); }}
    .person {{ position: relative; width: min(44vw, 260px); height: min(68vh, 420px); }}
    .head {{ position: absolute; left: 50%; top: 0; width: 42%; height: 28%; transform: translateX(-50%); border-radius: 44% 44% 40% 40%; background: #d7b99a; box-shadow: inset 0 -14px 0 rgba(0,0,0,.08); }}
    .hair {{ position: absolute; left: 27%; top: -2%; width: 46%; height: 14%; border-radius: 48% 48% 20% 20%; background: #1f2937; }}
    .eye {{ position: absolute; top: 42%; width: 9%; height: 4%; border-radius: 999px; background: #111827; }}
    .eye.left {{ left: 36%; }}
    .eye.right {{ right: 36%; }}
    .mouth {{ position: absolute; left: 43%; top: 68%; width: 14%; height: 4%; border-radius: 999px; background: #7f1d1d; animation: talk .32s infinite alternate; }}
    .body {{ position: absolute; left: 16%; top: 29%; width: 68%; height: 58%; border-radius: 34% 34% 8% 8%; background: linear-gradient(145deg, #0f766e, #155e75); }}
    .caption {{ position: absolute; left: 4vw; right: 4vw; bottom: 4vh; padding: 18px 20px; background: rgba(2, 6, 23, .72); border: 1px solid rgba(255,255,255,.16); border-radius: 8px; }}
    .caption strong {{ display: block; margin-bottom: 6px; color: #facc15; font-size: clamp(18px, 2vw, 28px); }}
    .caption span {{ display: block; color: #cbd5e1; font-size: clamp(14px, 1.4vw, 20px); }}
    .caption p {{ margin: 10px 0 0; line-height: 1.5; font-size: clamp(16px, 1.8vw, 26px); }}
    @keyframes talk {{ from {{ height: 4%; transform: translateY(0); }} to {{ height: 10%; transform: translateY(-2px); }} }}
  </style>
</head>
<body>
  <main class="stage">
    <section class="person" aria-label="mock digital human">
      <div class="body"></div>
      <div class="head"><div class="hair"></div><div class="eye left"></div><div class="eye right"></div><div class="mouth"></div></div>
    </section>
    <section class="caption">
      <strong>{merchant}</strong>
      <span>{title} / updated {updated_at}</span>
      <span>{audio_line}</span>
      <p>{text}</p>
    </section>
  </main>
  <script>setTimeout(() => location.reload(), 1000)</script>
</body>
</html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a mock avatar service for local integration tests.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9000)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), MockAvatarHandler)
    print(f"Mock avatar page: http://{args.host}:{args.port}/avatar")
    print(f"Speak endpoint:    http://{args.host}:{args.port}/api/speak")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nMock avatar service stopped.")


if __name__ == "__main__":
    main()
