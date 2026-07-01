from __future__ import annotations

import json
from pathlib import Path

from app import avatar, content, obs, tts
from app.models import Deal, PlaylistItem, RuntimeState, ScriptSegment


class PlaylistService:
    def __init__(self, deals: dict[str, Deal], project_root: Path):
        self.deals = deals
        self.project_root = project_root
        self.audio_dir = project_root / "output" / "audio"
        self.video_dir = project_root / "output" / "video"
        self.playlist_dir = project_root / "output" / "playlist"
        self.preloaded: dict[str, list[PlaylistItem]] = {}
        self.active_queue: list[PlaylistItem] = []
        self.state = RuntimeState()

    def list_deals(self) -> list[Deal]:
        return list(self.deals.values())

    def preload_deal(self, deal_id: str) -> list[PlaylistItem]:
        deal = self._get_deal(deal_id)
        segments = content.generate_script(deal)
        items = [self._render_segment(segment) for segment in segments]
        self.preloaded[deal_id] = items
        self.state.preloaded_deal_ids.add(deal_id)
        self._write_playlist(deal_id, items)
        return items

    def request_switch(self, deal_id: str) -> None:
        self._get_deal(deal_id)
        if deal_id not in self.preloaded:
            self.preload_deal(deal_id)
        self.state.pending_switch_deal_id = deal_id

    def switch_now(self, deal_id: str) -> None:
        self._activate(deal_id)

    def play_next(self) -> PlaylistItem | None:
        if self.state.pending_switch_deal_id:
            self._activate(self.state.pending_switch_deal_id)
            self.state.pending_switch_deal_id = None

        if not self.active_queue:
            return None

        if self.state.active_index >= len(self.active_queue):
            self.state.active_index = 0

        item = self.active_queue[self.state.active_index]
        self.state.active_index += 1

        deal = self._get_deal(item.deal_id)
        obs.write_obs_state(self.playlist_dir, deal, item)
        return item

    def insert_answer_after_current(self, question: str) -> PlaylistItem:
        if not self.state.active_deal_id:
            raise RuntimeError("No active deal. Switch to a deal before asking questions.")
        deal = self._get_deal(self.state.active_deal_id)
        segment = content.generate_answer(deal, question)
        item = self._render_segment(segment)
        insert_at = min(self.state.active_index, len(self.active_queue))
        self.active_queue.insert(insert_at, item)
        return item

    def status(self) -> dict[str, object]:
        return {
            "active_deal_id": self.state.active_deal_id,
            "pending_switch_deal_id": self.state.pending_switch_deal_id,
            "active_index": self.state.active_index,
            "active_queue_size": len(self.active_queue),
            "preloaded_deal_ids": sorted(self.state.preloaded_deal_ids),
        }

    def _activate(self, deal_id: str) -> None:
        if deal_id not in self.preloaded:
            self.preload_deal(deal_id)
        self.active_queue = list(self.preloaded[deal_id])
        self.state.active_deal_id = deal_id
        self.state.active_index = 0

    def _render_segment(self, segment: ScriptSegment) -> PlaylistItem:
        audio_path, duration_ms = tts.synthesize_speech(segment, self.audio_dir)
        video_path = avatar.render_avatar_clip(audio_path, segment, self.video_dir)
        return PlaylistItem(
            item_id=segment.segment_id,
            deal_id=segment.deal_id,
            text=segment.text,
            audio_path=str(audio_path),
            video_path=str(video_path),
            duration_ms=duration_ms,
        )

    def _write_playlist(self, deal_id: str, items: list[PlaylistItem]) -> None:
        self.playlist_dir.mkdir(parents=True, exist_ok=True)
        path = self.playlist_dir / f"{deal_id}.json"
        path.write_text(
            json.dumps([item.to_dict() for item in items], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _get_deal(self, deal_id: str) -> Deal:
        try:
            return self.deals[deal_id]
        except KeyError as exc:
            raise KeyError(f"Unknown deal_id: {deal_id}") from exc
