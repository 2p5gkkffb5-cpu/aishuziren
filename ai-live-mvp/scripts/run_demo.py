from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.playlist import PlaylistService
from app.product_store import load_deals


def main() -> None:
    deals = load_deals(PROJECT_ROOT / "data" / "deals.csv")
    service = PlaylistService(deals, PROJECT_ROOT)

    print("Loaded deals:")
    for deal in service.list_deals():
        print(f"- {deal.deal_id}: {deal.merchant_name} / {deal.title} / CNY {deal.price}")

    print("\nPreload and start D001")
    service.switch_now("D001")
    first = service.play_next()
    print(f"playing: {first.item_id} -> {first.text}" if first else "nothing to play")

    print("\nRequest switch to D002 after current sentence")
    service.request_switch("D002")
    second = service.play_next()
    print(f"playing: {second.item_id} -> {second.text}" if second else "nothing to play")

    print("\nInsert a live question")
    inserted = service.insert_answer_after_current("周末能不能用？")
    print(f"inserted: {inserted.item_id}")
    third = service.play_next()
    print(f"playing: {third.item_id} -> {third.text}" if third else "nothing to play")

    print("\nRuntime status:")
    print(service.status())
    print("\nOBS files written under output/playlist/")


if __name__ == "__main__":
    main()
