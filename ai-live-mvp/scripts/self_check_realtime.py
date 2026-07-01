from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.product_store import load_deals
from app.realtime import LiveRuntime, render_console


def main() -> None:
    runtime = LiveRuntime(load_deals(PROJECT_ROOT / "data" / "deals.csv"))

    assert runtime.status()["active_deal_id"] == "D001"
    runtime.switch_deal("D002")
    assert runtime.status()["active_deal_id"] == "D002"

    before = len(runtime.status()["recent_comments"])
    try:
        runtime.add_comment("   ")
    except ValueError:
        pass
    else:
        raise AssertionError("empty comment should be rejected")
    assert len(runtime.status()["recent_comments"]) == before

    runtime.add_comment("多少钱？", "测试观众")
    assert runtime.status()["recent_comments"][-1]["text"] == "多少钱？"

    runtime.set_avatar_source("http://127.0.0.1:9000/avatar")
    assert runtime.status()["avatar_source_url"] == "http://127.0.0.1:9000/avatar"
    assert runtime.status()["avatar_state"] == "source-ready"

    runtime.speak("这是一条实时播报测试。")
    status = runtime.status()
    assert status["current_text"] == "这是一条实时播报测试。"
    assert status["speaking_state"] == "speaking"
    assert status["avatar_state"] == "source-speaking"

    runtime.set_fallback(True)
    assert runtime.status()["fallback_state"] == "active"
    runtime.set_fallback(False)
    assert runtime.status()["fallback_state"] == "off"
    assert runtime.status()["avatar_state"] == "source-ready"

    console_html = render_console()
    assert "Promise.all([fetch('/api/status')" not in console_html
    assert "setInterval(refresh" not in console_html
    assert "refreshDeals().finally(pollStatus)" in console_html

    print("realtime self-check passed")


if __name__ == "__main__":
    main()
