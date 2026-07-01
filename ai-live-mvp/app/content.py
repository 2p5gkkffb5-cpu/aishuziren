from __future__ import annotations

from app.models import Deal, ScriptSegment


def generate_script(deal: Deal) -> list[ScriptSegment]:
    highlights = "、".join(part.strip() for part in deal.highlights.split(";") if part.strip())
    return [
        ScriptSegment(
            segment_id=f"{deal.deal_id}_01_opening",
            deal_id=deal.deal_id,
            kind="opening",
            text=f"现在讲的是{deal.merchant_name}的{deal.title}，团购价{deal.price}元，原价{deal.original_price}元。",
            priority=10,
        ),
        ScriptSegment(
            segment_id=f"{deal.deal_id}_02_package",
            deal_id=deal.deal_id,
            kind="package",
            text=f"这个套餐包含{deal.package_items}，适合想省心吃一顿的朋友。",
            priority=20,
        ),
        ScriptSegment(
            segment_id=f"{deal.deal_id}_03_location",
            deal_id=deal.deal_id,
            kind="location",
            text=f"门店在{deal.address}，属于{deal.business_area}，过去吃比较方便。",
            priority=30,
        ),
        ScriptSegment(
            segment_id=f"{deal.deal_id}_04_rules",
            deal_id=deal.deal_id,
            kind="rules",
            text=f"使用规则要看清楚：{deal.valid_time}，{deal.reservation_required}，{deal.holiday_policy}，{deal.refund_policy}。",
            priority=40,
        ),
        ScriptSegment(
            segment_id=f"{deal.deal_id}_05_cta",
            deal_id=deal.deal_id,
            kind="call_to_action",
            text=f"它的亮点是{highlights or '性价比不错'}。想去附近吃饭的，可以先把券领上，具体规则以下单页面为准。",
            priority=50,
        ),
    ]


def generate_answer(deal: Deal, question: str) -> ScriptSegment:
    clean_question = question.strip()
    if clean_question and clean_question[-1] not in "。！？!?":
        clean_question = f"{clean_question}。"
    text = (
        f"关于{deal.merchant_name}这个套餐，刚才有朋友问：{clean_question}"
        f"我这边能确认的是：{deal.valid_time}，{deal.reservation_required}，{deal.refund_policy}。"
        "更细的限制以页面券面规则和门店实际接待为准。"
    )
    return ScriptSegment(
        segment_id=f"{deal.deal_id}_qa",
        deal_id=deal.deal_id,
        kind="qa",
        text=text,
        priority=5,
    )
