from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class CommentIntent:
    action: str
    raw_text: str
    target_deal_id: str = ""
    priority: int = 10


def classify_comment(text: str) -> CommentIntent:
    raw_text = text.strip()
    normalized = raw_text.lower()
    target_deal_id = _extract_deal_id(raw_text)

    if target_deal_id and any(keyword in raw_text for keyword in ("换", "切", "讲一下", "讲讲")):
        return CommentIntent("switch_product", raw_text, target_deal_id, priority=100)
    if "还有别" in raw_text or "下一个" in raw_text:
        return CommentIntent("next_product", raw_text, priority=80)
    if "多少钱" in raw_text or "价格" in raw_text or "几块" in raw_text:
        return CommentIntent("answer_price", raw_text, priority=50)
    if "优惠" in raw_text or "便宜" in raw_text:
        return CommentIntent("answer_discount", raw_text, priority=50)
    if "怎么买" in raw_text or "哪里买" in raw_text or "下单" in raw_text:
        return CommentIntent("answer_purchase", raw_text, priority=50)
    if "几个人" in raw_text or "几人" in raw_text or "多少人" in raw_text:
        return CommentIntent("answer_people", raw_text, priority=50)
    if "门店" in raw_text or "地址" in raw_text or "在哪里" in raw_text or "哪儿" in raw_text:
        return CommentIntent("answer_location", raw_text, priority=50)
    if "有效期" in raw_text or "多久" in raw_text or "过期" in raw_text:
        return CommentIntent("answer_valid_time", raw_text, priority=50)
    if "退款" in raw_text or "能退" in raw_text or "可退" in raw_text:
        return CommentIntent("answer_refund", raw_text, priority=50)
    if normalized.startswith("d") and _extract_deal_id(raw_text):
        return CommentIntent("switch_product", raw_text, target_deal_id, priority=90)
    return CommentIntent("general_qa", raw_text, priority=10)


def _extract_deal_id(text: str) -> str:
    match = re.search(r"\bD\d{3,}\b", text, re.IGNORECASE)
    return match.group(0).upper() if match else ""
