from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from app.models import Deal, ScriptSegment


@dataclass(frozen=True)
class AvatarSpeakResult:
    ok: bool
    endpoint: str
    status_code: int | None = None
    response: dict[str, object] | None = None
    error: str = ""


class AvatarServiceClient:
    def __init__(self, timeout_seconds: float = 3.0):
        self.timeout_seconds = timeout_seconds

    def speak(
        self,
        source_url: str,
        text: str,
        deal: Deal,
        audio_path: str = "",
        audio_duration_ms: int = 0,
        audio_provider: str = "",
    ) -> AvatarSpeakResult:
        base_url = self._base_url(source_url)
        payload = {
            "text": text,
            "audio_path": audio_path,
            "audio_duration_ms": audio_duration_ms,
            "audio_provider": audio_provider,
            "deal_id": deal.deal_id,
            "deal": {
                "merchant_name": deal.merchant_name,
                "title": deal.title,
                "price": deal.price,
                "original_price": deal.original_price,
                "package_items": deal.package_items,
                "address": deal.address,
                "business_area": deal.business_area,
                "valid_time": deal.valid_time,
                "reservation_required": deal.reservation_required,
                "refund_policy": deal.refund_policy,
                "highlights": deal.highlights,
            },
        }

        last_result: AvatarSpeakResult | None = None
        for path in ("/api/speak", "/speak"):
            endpoint = urljoin(base_url, path)
            result = self._post_json(endpoint, payload)
            if result.ok:
                return result
            last_result = result

        assert last_result is not None
        return last_result

    def health(self, source_url: str) -> AvatarSpeakResult:
        base_url = self._base_url(source_url)
        for path in ("/api/health", "/health"):
            endpoint = urljoin(base_url, path)
            result = self._get_json(endpoint)
            if result.ok:
                return result
        return AvatarSpeakResult(False, urljoin(base_url, "/health"), error="avatar health endpoint is unavailable")

    def get_status_url(self, status_url: str) -> AvatarSpeakResult:
        return self._get_json(status_url)

    @staticmethod
    def _base_url(source_url: str) -> str:
        parsed = urlparse(source_url)
        if not parsed.scheme or not parsed.netloc:
            raise ValueError("Avatar source URL must be an absolute http(s) URL.")
        return f"{parsed.scheme}://{parsed.netloc}"

    def _post_json(self, endpoint: str, payload: dict[str, object]) -> AvatarSpeakResult:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            endpoint,
            data=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        return self._send(request, endpoint)

    def _get_json(self, endpoint: str) -> AvatarSpeakResult:
        request = Request(endpoint, method="GET")
        return self._send(request, endpoint)

    def _send(self, request: Request, endpoint: str) -> AvatarSpeakResult:
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
                data = json.loads(raw) if raw else {}
                if not isinstance(data, dict):
                    data = {"data": data}
                return AvatarSpeakResult(True, endpoint, response.status, data)
        except HTTPError as error:
            return AvatarSpeakResult(False, endpoint, error.code, error=self._read_error(error))
        except (OSError, URLError, TimeoutError) as error:
            return AvatarSpeakResult(False, endpoint, error=str(error))
        except json.JSONDecodeError as error:
            return AvatarSpeakResult(False, endpoint, error=f"invalid json response: {error}")

    @staticmethod
    def _read_error(error: HTTPError) -> str:
        try:
            body = error.read().decode("utf-8")
        except OSError:
            body = ""
        return body or str(error)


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
