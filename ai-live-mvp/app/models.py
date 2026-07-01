from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Deal:
    deal_id: str
    merchant_name: str
    title: str
    price: str
    original_price: str
    package_items: str
    address: str
    business_area: str
    valid_time: str
    reservation_required: str
    holiday_policy: str
    refund_policy: str
    parking: str
    phone: str
    highlights: str
    forbidden_terms: str
    faq_json: str = ""
    image_paths: str = ""
    video_paths: str = ""

    @classmethod
    def from_row(cls, row: dict[str, str]) -> "Deal":
        return cls(**{field_name: row.get(field_name, "") for field_name in cls.__dataclass_fields__})


@dataclass(frozen=True)
class ScriptSegment:
    segment_id: str
    deal_id: str
    kind: str
    text: str
    priority: int


@dataclass(frozen=True)
class PlaylistItem:
    item_id: str
    deal_id: str
    text: str
    audio_path: str
    video_path: str
    duration_ms: int
    status: str = "ready"

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "deal_id": self.deal_id,
            "text": self.text,
            "audio_path": self.audio_path,
            "video_path": self.video_path,
            "duration_ms": self.duration_ms,
            "status": self.status,
        }


@dataclass
class RuntimeState:
    active_deal_id: str | None = None
    pending_switch_deal_id: str | None = None
    active_index: int = 0
    preloaded_deal_ids: set[str] = field(default_factory=set)
