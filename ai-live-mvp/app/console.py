from __future__ import annotations

from pathlib import Path

from app.playlist import PlaylistService
from app.product_store import load_deals


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def build_service() -> PlaylistService:
    deals = load_deals(PROJECT_ROOT / "data" / "deals.csv")
    return PlaylistService(deals, PROJECT_ROOT)


def main() -> None:
    service = build_service()
    print("AI Live MVP console. Type 'help' for commands.")

    while True:
        try:
            raw = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not raw:
            continue

        command, _, arg = raw.partition(" ")
        command = command.lower()
        arg = arg.strip()

        try:
            if command == "help":
                print("commands: list, preload <deal_id>, switch <deal_id>, play, ask <question>, status, quit")
            elif command == "list":
                for deal in service.list_deals():
                    print(f"{deal.deal_id} | {deal.merchant_name} | {deal.title} | CNY {deal.price}")
            elif command == "preload":
                items = service.preload_deal(arg)
                print(f"preloaded {arg}: {len(items)} items")
            elif command == "switch":
                service.request_switch(arg)
                print(f"switch requested: {arg}. It will take effect before the next item.")
            elif command == "play":
                item = service.play_next()
                if item:
                    print(f"playing {item.item_id}: {item.text}")
                else:
                    print("nothing to play. Use switch <deal_id> first.")
            elif command == "ask":
                item = service.insert_answer_after_current(arg)
                print(f"answer inserted: {item.item_id}")
            elif command == "status":
                print(service.status())
            elif command in {"quit", "exit"}:
                break
            else:
                print(f"unknown command: {command}")
        except Exception as error:
            print(f"error: {error}")


if __name__ == "__main__":
    main()
