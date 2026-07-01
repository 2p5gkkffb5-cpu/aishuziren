from __future__ import annotations

import html
import json
from pathlib import Path

from app.models import Deal, PlaylistItem


def write_obs_state(output_dir: Path, deal: Deal, item: PlaylistItem) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    state_path = output_dir / "current_state.json"
    card_path = output_dir / "current_card.html"

    state_path.write_text(
        json.dumps(
            {
                "deal_id": deal.deal_id,
                "merchant_name": deal.merchant_name,
                "title": deal.title,
                "price": deal.price,
                "original_price": deal.original_price,
                "package_items": deal.package_items,
                "address": deal.address,
                "business_area": deal.business_area,
                "current_text": item.text,
                "audio_path": item.audio_path,
                "video_path": item.video_path,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    card_path.write_text(_render_card_html(deal, item), encoding="utf-8")


def _render_card_html(deal: Deal, item: PlaylistItem) -> str:
    merchant = html.escape(deal.merchant_name)
    title = html.escape(deal.title)
    price = html.escape(deal.price)
    original_price = html.escape(deal.original_price)
    package_items = html.escape(deal.package_items)
    address = html.escape(deal.address)
    text = html.escape(item.text)

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta http-equiv="refresh" content="2">
  <style>
    body {{
      margin: 0;
      width: 520px;
      min-height: 360px;
      font-family: Arial, "Microsoft YaHei", sans-serif;
      background: rgba(8, 12, 18, 0.86);
      color: #fff;
    }}
    .card {{
      box-sizing: border-box;
      width: 100%;
      padding: 24px;
      border: 2px solid rgba(255,255,255,0.22);
    }}
    .merchant {{ font-size: 22px; color: #ffd66b; margin-bottom: 10px; }}
    .title {{ font-size: 34px; font-weight: 700; margin-bottom: 16px; }}
    .price {{ font-size: 54px; font-weight: 800; color: #ff5a3c; }}
    .original {{ font-size: 22px; color: #aeb7c2; text-decoration: line-through; margin-left: 12px; }}
    .line {{ font-size: 20px; line-height: 1.45; margin-top: 16px; }}
    .talk {{ margin-top: 20px; padding-top: 18px; border-top: 1px solid rgba(255,255,255,0.18); color: #dfe7ef; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="merchant">{merchant}</div>
    <div class="title">{title}</div>
    <div><span class="price">¥{price}</span><span class="original">¥{original_price}</span></div>
    <div class="line">{package_items}</div>
    <div class="line">{address}</div>
    <div class="line talk">{text}</div>
  </div>
</body>
</html>
"""
