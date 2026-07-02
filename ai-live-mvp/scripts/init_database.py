from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.database import LiveDatabase
from app.product_store import load_deals


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize the AI live SQLite database from CSV seed data.")
    parser.add_argument("--db", default=str(PROJECT_ROOT / "output" / "live.db"))
    parser.add_argument("--csv", default=str(PROJECT_ROOT / "data" / "deals.csv"))
    args = parser.parse_args()

    deals = load_deals(Path(args.csv))
    db = LiveDatabase(Path(args.db))
    try:
        db.initialize()
        db.upsert_deals(deals.values())
        print(f"Initialized database: {args.db}")
        print(f"Imported deals: {len(deals)}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
