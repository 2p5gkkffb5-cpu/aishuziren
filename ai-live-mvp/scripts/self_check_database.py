from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.database import LiveDatabase
from app.models import ScriptSegment
from app.product_store import load_deals, load_deals_from_database


def main() -> None:
    db_path = PROJECT_ROOT / "output" / "self_check_live.db"
    if db_path.exists():
        db_path.unlink()

    csv_deals = load_deals(PROJECT_ROOT / "data" / "deals.csv")
    db = LiveDatabase(db_path)
    db.initialize()
    db.upsert_deals(csv_deals.values())

    deals = db.list_deals()
    assert len(deals) == len(csv_deals)
    assert deals["D001"].merchant_name == csv_deals["D001"].merchant_name
    assert deals["D001"].title == csv_deals["D001"].title
    assert deals["D001"].category == "美食团购券"
    assert "烤肉" in deals["D001"].description
    assert deals["D001"].discount_info
    assert deals["D001"].target_people
    assert deals["D001"].live_priority >= 0
    assert deals["D001"].enabled is True

    one = db.get_deal("D002")
    assert one is not None
    assert one.deal_id == "D002"
    assert db.get_deal("missing") is None

    db.set_setting("rtmp_url", "rtmp://push.example.com/live/key")
    db.set_setting("avatar_mode", "mock")
    assert db.get_setting("rtmp_url") == "rtmp://push.example.com/live/key"
    assert db.get_setting("avatar_mode") == "mock"
    assert db.get_setting("missing", "fallback") == "fallback"

    db.save_live_task_state(
        state="running",
        deal_id="D001",
        queue=[
            ScriptSegment("D001_02", "D001", "package", "套餐内容测试", 2),
            ScriptSegment("D001_03", "D001", "rules", "使用规则测试", 3),
        ],
        last_segment_id="D001_01",
        started_at=123.0,
        loop_count=7,
        next_tick_at=456.0,
    )
    live_state = db.get_live_task_state()
    assert live_state is not None
    assert live_state["state"] == "running"
    assert live_state["deal_id"] == "D001"
    assert live_state["last_segment_id"] == "D001_01"
    assert live_state["loop_count"] == 7
    assert live_state["next_tick_at"] == 456.0
    assert live_state["queue"][0].segment_id == "D001_02"

    db.close()
    db = LiveDatabase(db_path)
    db.initialize()
    reopened_live_state = db.get_live_task_state()
    assert reopened_live_state is not None
    assert reopened_live_state["state"] == "running"
    assert reopened_live_state["queue"][1].segment_id == "D001_03"

    db.enqueue_comment(
        queue_id=1,
        author="tester",
        text="这个多少钱",
        action="answer_price",
        target_deal_id="",
        priority=50,
        created_at=111.0,
    )
    db.enqueue_comment(
        queue_id=2,
        author="tester",
        text="换商品 D002",
        action="switch_product",
        target_deal_id="D002",
        priority=100,
        created_at=112.0,
    )
    pending_comments = db.list_pending_comments()
    assert [comment["queue_id"] for comment in pending_comments] == [2, 1]
    db.mark_comment_processed(2)
    remaining_comments = db.list_pending_comments()
    assert [comment["queue_id"] for comment in remaining_comments] == [1]
    cleared_count = db.clear_pending_comments()
    assert cleared_count == 1
    assert db.list_pending_comments() == []

    stored_deals = load_deals_from_database(db_path)
    assert stored_deals["D003"].deal_id == "D003"
    assert stored_deals["D003"].merchant_name == csv_deals["D003"].merchant_name
    assert stored_deals["D003"].enabled is True

    db.close()
    print("database self-check passed")


if __name__ == "__main__":
    main()
