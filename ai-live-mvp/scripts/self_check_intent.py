from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.intent import classify_comment


def main() -> None:
    assert classify_comment("换商品 D002").action == "switch_product"
    assert classify_comment("讲一下 D003").target_deal_id == "D003"
    assert classify_comment("这个多少钱").action == "answer_price"
    assert classify_comment("有什么优惠").action == "answer_discount"
    assert classify_comment("怎么买").action == "answer_purchase"
    assert classify_comment("适合几个人吃").action == "answer_people"
    assert classify_comment("门店在哪里").action == "answer_location"
    assert classify_comment("有效期多久").action == "answer_valid_time"
    assert classify_comment("能不能退款").action == "answer_refund"
    assert classify_comment("还有别的吗").action == "next_product"
    assert classify_comment("味道怎么样").action == "general_qa"

    result = classify_comment("换商品 D002")
    assert result.priority == 100
    assert result.raw_text == "换商品 D002"

    print("intent self-check passed")


if __name__ == "__main__":
    main()
