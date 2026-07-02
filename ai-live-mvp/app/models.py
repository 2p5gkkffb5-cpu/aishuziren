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
    category: str = ""
    description: str = ""
    discount_info: str = ""
    target_people: str = ""
    live_priority: int = 0
    enabled: bool = True

    @classmethod
    def from_row(cls, row: dict[str, object]) -> "Deal":
        values: dict[str, object] = {}
        for field_name in cls.__dataclass_fields__:
            raw = row.get(field_name, "")
            if field_name == "live_priority":
                values[field_name] = _to_int(raw, 0)
            elif field_name == "enabled":
                values[field_name] = _to_bool(raw, True)
            else:
                values[field_name] = str(raw or "")
        return cls(**values)


@dataclass(frozen=True)
class ScriptSegment:
    segment_id: str
    deal_id: str
    kind: str
    text: str
    priority: int

    def to_dict(self) -> dict[str, object]:
        return {
            "segment_id": self.segment_id,
            "deal_id": self.deal_id,
            "kind": self.kind,
            "text": self.text,
            "priority": self.priority,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "ScriptSegment":
        return cls(
            segment_id=str(data.get("segment_id", "")),
            deal_id=str(data.get("deal_id", "")),
            kind=str(data.get("kind", "")),
            text=str(data.get("text", "")),
            priority=_to_int(data.get("priority", 0), 0),
        )


@dataclass(frozen=True)
class GeneratedScript:
    script_id: str
    deal_id: str
    template_version: str
    segments: list[ScriptSegment]
    created_at: str = ""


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


def _to_int(value: object, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _to_bool(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if not text:
        return default
    return text in {"1", "true", "yes", "on", "启用", "是"}
