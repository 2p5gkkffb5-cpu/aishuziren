from __future__ import annotations

from app.llm import LLMConfig, generate_text, is_llm_enabled
from app.models import Deal, ScriptSegment


def generate_script(deal: Deal, config: LLMConfig | None = None) -> list[ScriptSegment]:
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
            text=f"它的亮点是{_highlights(deal) or '性价比不错'}。想去附近吃饭的，可以先把券领上，具体规则以下单页面为准。",
            priority=50,
        ),
    ]


def generate_answer(deal: Deal, question: str, config: LLMConfig | None = None) -> ScriptSegment:
    config = config or LLMConfig.from_env()
    if is_llm_enabled(config):
        try:
            text = generate_text(
                system_prompt=(
                    "你是美食团购直播间的数字人主播。"
                    "回答必须口语化、简短、稳妥，只能基于给定商品信息。"
                    "不要承诺未提供的信息，不要使用禁用词。"
                ),
                user_prompt=_answer_prompt(deal, question),
                config=config,
            )
        except RuntimeError:
            text = _template_answer(deal, question)
    else:
        text = _template_answer(deal, question)

    return ScriptSegment(
        segment_id=f"{deal.deal_id}_qa",
        deal_id=deal.deal_id,
        kind="qa",
        text=text,
        priority=5,
    )


def _answer_prompt(deal: Deal, question: str) -> str:
    return f"""商品信息：
- 商家：{deal.merchant_name}
- 套餐：{deal.title}
- 价格：{deal.price} 元，原价 {deal.original_price} 元
- 内容：{deal.package_items}
- 地址：{deal.address}
- 商圈：{deal.business_area}
- 有效期：{deal.valid_time}
- 预约规则：{deal.reservation_required}
- 节假日规则：{deal.holiday_policy}
- 退款规则：{deal.refund_policy}
- 停车：{deal.parking}
- 亮点：{_highlights(deal)}
- 禁用词：{deal.forbidden_terms}

观众问题：{question.strip()}

请输出 1 段直播口播回答，50 字以内。"""


def _template_answer(deal: Deal, question: str) -> str:
    clean_question = question.strip()
    if clean_question and clean_question[-1] not in "。！？?":
        clean_question = f"{clean_question}。"
    return (
        f"关于{deal.merchant_name}这个套餐，刚才有朋友问：{clean_question}"
        f"我这边能确认的是：{deal.valid_time}，{deal.reservation_required}，{deal.refund_policy}。"
        "更细的限制以页面券面规则和门店实际接待为准。"
    )


def _highlights(deal: Deal) -> str:
    return "、".join(part.strip() for part in deal.highlights.split(";") if part.strip())
