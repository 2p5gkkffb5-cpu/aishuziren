from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.danmaku_f2 import F2DanmakuConfig
from app.realtime import run_server
from app.runtime_config import load_env_file


def main() -> None:
    load_env_file(PROJECT_ROOT / ".env")
    parser = argparse.ArgumentParser(description="Run the local realtime AI live MVP server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--avatar-source-url", default=os.environ.get("AVATAR_SOURCE_URL", ""))
    parser.add_argument("--db-path", default=os.environ.get("LIVE_DB_PATH", ""))
    parser.add_argument("--admin-token", default=os.environ.get("ADMIN_TOKEN", ""))
    parser.add_argument("--danmaku-provider", default=os.environ.get("DANMAKU_PROVIDER", "mock"))
    parser.add_argument("--douyin-live-id", default=os.environ.get("DOUYIN_LIVE_ID", ""))
    parser.add_argument("--douyin-cookie", default=os.environ.get("DOUYIN_COOKIE", ""))
    parser.add_argument(
        "--comment-reply-cooldown-seconds",
        type=float,
        default=float(os.environ.get("COMMENT_REPLY_COOLDOWN_SECONDS", "8")),
    )
    parser.add_argument(
        "--avatar-speak-max-attempts",
        type=int,
        default=int(os.environ.get("AVATAR_SPEAK_MAX_ATTEMPTS", "3")),
    )
    parser.add_argument(
        "--avatar-speak-retry-delay-seconds",
        type=float,
        default=float(os.environ.get("AVATAR_SPEAK_RETRY_DELAY_SECONDS", "0.25")),
    )
    args = parser.parse_args()
    try:
        db_path = Path(args.db_path) if args.db_path else None
        danmaku_config = F2DanmakuConfig.from_mapping(
            {
                "DANMAKU_PROVIDER": args.danmaku_provider,
                "DOUYIN_LIVE_ID": args.douyin_live_id,
                "DOUYIN_COOKIE": args.douyin_cookie,
                "DOUYIN_USER_AGENT": os.environ.get("DOUYIN_USER_AGENT", ""),
                "DANMAKU_SHOW_MESSAGE": os.environ.get("DANMAKU_SHOW_MESSAGE", ""),
            }
        )
        run_server(
            PROJECT_ROOT,
            args.host,
            args.port,
            avatar_source_url=args.avatar_source_url,
            db_path=db_path,
            admin_token=args.admin_token,
            danmaku_config=danmaku_config,
            comment_reply_cooldown_seconds=args.comment_reply_cooldown_seconds,
            avatar_speak_max_attempts=args.avatar_speak_max_attempts,
            avatar_speak_retry_delay_seconds=args.avatar_speak_retry_delay_seconds,
        )
    except KeyboardInterrupt:
        print("\nRealtime server stopped.")


if __name__ == "__main__":
    main()
