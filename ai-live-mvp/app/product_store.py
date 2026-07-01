from __future__ import annotations

import csv
from pathlib import Path

from app.models import Deal


def load_deals(csv_path: Path) -> dict[str, Deal]:
    if not csv_path.exists():
        raise FileNotFoundError(f"Deal CSV not found: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        deals = [Deal.from_row(row) for row in reader]

    return {deal.deal_id: deal for deal in deals}
