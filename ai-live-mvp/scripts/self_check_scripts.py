from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.database import LiveDatabase
from app.product_store import load_deals
from app.script_service import ScriptService


def main() -> None:
    db_path = PROJECT_ROOT / "output" / "self_check_scripts.db"
    if db_path.exists():
        db_path.unlink()

    db = LiveDatabase(db_path)
    db.initialize()
    db.upsert_deals(load_deals(PROJECT_ROOT / "data" / "deals.csv").values())

    service = ScriptService(db)
    script = service.generate_for_deal("D001")
    again = service.generate_for_deal("D001")

    assert script.script_id == again.script_id
    assert script.deal_id == "D001"
    assert script.template_version == "v1"
    assert len(script.segments) >= 5
    assert script.segments[0].deal_id == "D001"
    assert "城南炭火烤肉" in script.segments[0].text

    refreshed = service.generate_for_deal("D001", force_refresh=True)
    assert refreshed.script_id != script.script_id
    assert len(service.list_scripts("D001")) == 2

    try:
        service.generate_for_deal("missing")
    except KeyError:
        pass
    else:
        raise AssertionError("missing deal should fail")

    db.close()
    print("scripts self-check passed")


if __name__ == "__main__":
    main()
