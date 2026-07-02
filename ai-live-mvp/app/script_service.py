from __future__ import annotations

from app.content import generate_script
from app.database import LiveDatabase
from app.models import GeneratedScript


class ScriptService:
    def __init__(self, database: LiveDatabase, template_version: str = "v1") -> None:
        self.database = database
        self.template_version = template_version

    def generate_for_deal(self, deal_id: str, force_refresh: bool = False) -> GeneratedScript:
        if not force_refresh:
            cached = self.database.get_latest_generated_script(deal_id, self.template_version)
            if cached:
                return cached

        deal = self.database.get_deal(deal_id)
        if deal is None:
            raise KeyError(f"Unknown deal_id: {deal_id}")

        segments = generate_script(deal)
        return self.database.save_generated_script(deal_id, self.template_version, segments)

    def list_scripts(self, deal_id: str) -> list[GeneratedScript]:
        return self.database.list_generated_scripts(deal_id)
