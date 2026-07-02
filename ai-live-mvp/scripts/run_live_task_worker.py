from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the unattended live task tick worker.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--admin-token", default="")
    parser.add_argument("--deal-id", default="")
    parser.add_argument("--interval-seconds", type=int, default=20)
    args = parser.parse_args()

    interval = max(3, args.interval_seconds)
    base_url = args.base_url.rstrip("/")
    print(f"Live task worker: {base_url}, interval={interval}s")

    while True:
        status: dict[str, object] = {}
        try:
            status = get_json(f"{base_url}/api/status", args.admin_token)
            if status.get("live_task_state") != "running":
                payload = {"deal_id": args.deal_id or status.get("active_deal_id", "")}
                status = post_json(f"{base_url}/api/live/start", payload, args.admin_token)
                print(f"live task started: {status.get('live_task_deal_id')}")
            if not avatar_job_ready(status):
                status = post_json(f"{base_url}/api/avatar/job/status", {}, args.admin_token)
                if not avatar_job_ready(status):
                    print(f"waiting for avatar job: {status.get('avatar_job_state')}")
                    time.sleep(seconds_until_next_tick(status, interval))
                    continue
            status = post_json(f"{base_url}/api/live/tick", {}, args.admin_token)
            print(
                "live task tick: "
                f"deal={status.get('active_deal_id')} "
                f"segment={status.get('live_task_last_segment_id')} "
                f"remaining={status.get('live_task_queue_size')} "
                f"next_in={seconds_until_next_tick(status, interval)}s"
            )
        except (OSError, HTTPError, URLError, TimeoutError, ValueError) as error:
            print(f"live task worker error: {error}", file=sys.stderr)
            time.sleep(interval)
            continue
        time.sleep(seconds_until_next_tick(status, interval))


def seconds_until_next_tick(status: dict[str, object], fallback_interval: int, now: float | None = None) -> float:
    now = time.time() if now is None else now
    next_tick = status.get("live_task_next_tick_at")
    if isinstance(next_tick, (int, float)) and next_tick > now:
        return max(3, round(next_tick - now, 2))
    return max(3, fallback_interval)


def avatar_job_ready(status: dict[str, object]) -> bool:
    state = str(status.get("avatar_job_state", "") or "").strip().lower()
    if not state:
        return True
    return state in {"ready", "failed", "status-error", "unknown"}


def get_json(url: str, token: str) -> dict[str, object]:
    request = Request(url, headers=_headers(token), method="GET")
    return _send_json(request)


def post_json(url: str, payload: dict[str, object], token: str) -> dict[str, object]:
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=_headers(token, {"Content-Type": "application/json; charset=utf-8"}),
        method="POST",
    )
    return _send_json(request)


def _send_json(request: Request) -> dict[str, object]:
    with urlopen(request, timeout=10) as response:
        data = json.loads(response.read().decode("utf-8") or "{}")
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object response.")
    return data


def _headers(token: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = dict(extra or {})
    if token:
        headers["X-Admin-Token"] = token
    return headers


def seconds_until_next_tick(status: dict[str, object], fallback_interval: int, now: float | None = None) -> int:
    now_value = time.time() if now is None else now
    try:
        next_tick_at = float(status.get("live_task_next_tick_at", 0) or 0)
    except (TypeError, ValueError):
        next_tick_at = 0
    if next_tick_at <= 0:
        return max(3, int(fallback_interval))
    return max(3, int(round(next_tick_at - now_value)))


if __name__ == "__main__":
    main()
