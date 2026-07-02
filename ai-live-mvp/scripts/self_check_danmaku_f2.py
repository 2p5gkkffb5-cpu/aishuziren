from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.danmaku_f2 import F2DanmakuConfig, normalize_chat_message
from app.product_store import load_deals
from app.realtime import LiveRuntime


def main() -> None:
    config = F2DanmakuConfig.from_mapping(
        {
            "DANMAKU_PROVIDER": "f2",
            "DOUYIN_LIVE_ID": "277303127629",
            "DOUYIN_COOKIE": "ttwid=test;",
            "DANMAKU_SHOW_MESSAGE": "true",
        }
    )
    assert config.enabled is True
    assert config.live_id == "277303127629"
    assert config.cookie == "ttwid=test;"
    assert config.show_message is True

    comment = normalize_chat_message(
        {
            "content": "How much is this?",
            "user": {"nickname": "buyer-a"},
        }
    )
    assert comment is not None
    assert comment.author == "buyer-a"
    assert comment.text == "How much is this?"

    assert normalize_chat_message({"content": "   ", "user": {"nickname": "buyer-a"}}) is None

    runtime = LiveRuntime(load_deals(PROJECT_ROOT / "data" / "deals.csv"))
    runtime.configure_danmaku(config)
    status = runtime.status()
    assert status["comment_connection_state"] == "f2-configured"
    assert status["danmaku_provider"] == "f2"
    assert status["danmaku_live_id"] == "277303127629"

    runtime.ingest_live_comment("f2-user", "这个多少钱")
    status = runtime.status()
    assert status["recent_comments"][-1]["author"] == "f2-user"
    assert status["recent_comments"][-1]["text"] == "这个多少钱"

    print("f2 danmaku self-check passed")


if __name__ == "__main__":
    main()
