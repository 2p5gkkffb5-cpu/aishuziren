from __future__ import annotations

import base64
import csv
import heapq
import html
import hmac
import io
import json
import mimetypes
import re
import threading
import time
from dataclasses import dataclass, field, replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from app.avatar import AvatarServiceClient
from app.database import LiveDatabase
from app.danmaku_f2 import F2DanmakuConfig, F2DouyinDanmakuClient
from app.intent import classify_comment
from app.models import Deal, ScriptSegment
from app.product_store import load_deals, load_deals_from_database
from app.rtmp import build_rtmp_diagnostics
from app.runtime_config import Live247Config
from app.script_service import ScriptService
from app.tts_adapter import synthesize_text


@dataclass(frozen=True)
class LiveComment:
    comment_id: int
    author: str
    text: str
    created_at: float

    def to_dict(self) -> dict[str, object]:
        return {
            "comment_id": self.comment_id,
            "author": self.author,
            "text": self.text,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class LiveEvent:
    event_id: int
    event_type: str
    message: str
    level: str
    created_at: float
    details: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "message": self.message,
            "level": self.level,
            "created_at": self.created_at,
            "details": self.details,
        }


@dataclass(frozen=True)
class QueuedLiveComment:
    queue_id: int
    author: str
    text: str
    action: str
    target_deal_id: str
    priority: int
    created_at: float

    def to_dict(self) -> dict[str, object]:
        return {
            "queue_id": self.queue_id,
            "author": self.author,
            "text": self.text,
            "action": self.action,
            "target_deal_id": self.target_deal_id,
            "priority": self.priority,
            "created_at": self.created_at,
        }


class LiveRuntime:
    def __init__(
        self,
        deals: dict[str, Deal],
        max_comments: int = 50,
        max_events: int = 200,
        avatar_client: AvatarServiceClient | None = None,
        audio_output_dir: Path | None = None,
        event_log_path: Path | None = None,
        live_state_db_path: Path | None = None,
        comment_reply_cooldown_seconds: float = 8.0,
        max_comment_queue_size: int = 100,
        comment_queue_auto_start: bool = True,
        avatar_speak_max_attempts: int = 3,
        avatar_speak_retry_delay_seconds: float = 0.25,
    ):
        if not deals:
            raise ValueError("At least one deal is required.")
        self.deals = deals
        self.max_comments = max_comments
        self.max_events = max_events
        self.avatar_client = avatar_client or AvatarServiceClient()
        self.audio_output_dir = audio_output_dir or Path("output/audio/realtime")
        self.event_log_path = event_log_path
        self.live_state_db_path = live_state_db_path
        self._lock = threading.RLock()
        self._comment_seq = 0
        self._event_seq = 0
        self._comment_queue_seq = 0
        self.active_deal_id = next(iter(deals))
        self.comments: list[LiveComment] = []
        self.events: list[LiveEvent] = []
        self.comment_queue: list[tuple[int, int, QueuedLiveComment]] = []
        self.current_text = "实时数字人待机中。"
        self.speaking_state = "idle"
        self.avatar_state = "placeholder-ready"
        self.avatar_source_url = ""
        self.avatar_command_state = "not-configured"
        self.avatar_command_endpoint = ""
        self.avatar_job_id = ""
        self.avatar_job_state = ""
        self.avatar_job_status_url = ""
        self.avatar_job_output_video = ""
        self.avatar_job_updated_at = 0.0
        self.avatar_speak_max_attempts = max(1, int(avatar_speak_max_attempts))
        self.avatar_speak_retry_delay_seconds = max(0.0, float(avatar_speak_retry_delay_seconds))
        self.avatar_speak_attempt_count = 0
        self.avatar_speak_retry_count = 0
        self.last_audio_path = ""
        self.last_audio_duration_ms = 0
        self.last_audio_provider = ""
        self.fallback_state = "off"
        self.comment_connection_state = "mock"
        self.comment_reply_cooldown_seconds = max(0.0, float(comment_reply_cooldown_seconds))
        self.last_comment_reply_at = 0.0
        self.last_comment_intent_action = ""
        self.last_comment_skip_reason = ""
        self.comment_intent_skip_count = 0
        self.max_comment_queue_size = max(1, int(max_comment_queue_size))
        self.comment_queue_auto_start = comment_queue_auto_start
        self.comment_queue_paused = False
        self.comment_queue_worker_active = False
        self.comment_queue_received_count = 0
        self.comment_queue_processed_count = 0
        self.comment_queue_dropped_count = 0
        self.comment_queue_cleared_count = 0
        self.danmaku_config = F2DanmakuConfig()
        self.danmaku_client: F2DouyinDanmakuClient | None = None
        self.live_task_state = "stopped"
        self.live_task_deal_id = ""
        self.live_task_queue: list[ScriptSegment] = []
        self.live_task_last_segment_id = ""
        self.live_task_started_at = 0.0
        self.live_task_loop_count = 0
        self.live_task_next_tick_at = 0.0
        self.latest_error = ""
        self.updated_at = time.time()
        self._restore_comment_queue()
        self._record_event("runtime_started", "Live runtime started.", details={"active_deal_id": self.active_deal_id})

    def list_deals(self) -> list[dict[str, str]]:
        with self._lock:
            return [self._deal_to_dict(deal) for deal in self.deals.values()]

    def status(self) -> dict[str, object]:
        with self._lock:
            active = self.deals[self.active_deal_id]
            return {
                "active_deal_id": self.active_deal_id,
                "active_deal": self._deal_to_dict(active),
                "recent_comments": [comment.to_dict() for comment in self.comments],
                "recent_events": [event.to_dict() for event in self.events],
                "current_text": self.current_text,
                "speaking_state": self.speaking_state,
                "avatar_state": self.avatar_state,
                "avatar_source_url": self.avatar_source_url,
                "avatar_command_state": self.avatar_command_state,
                "avatar_command_endpoint": self.avatar_command_endpoint,
                "avatar_job_id": self.avatar_job_id,
                "avatar_job_state": self.avatar_job_state,
                "avatar_job_status_url": self.avatar_job_status_url,
                "avatar_job_output_video": self.avatar_job_output_video,
                "avatar_job_updated_at": self.avatar_job_updated_at,
                "avatar_speak_max_attempts": self.avatar_speak_max_attempts,
                "avatar_speak_retry_delay_seconds": self.avatar_speak_retry_delay_seconds,
                "avatar_speak_attempt_count": self.avatar_speak_attempt_count,
                "avatar_speak_retry_count": self.avatar_speak_retry_count,
                "last_audio_path": self.last_audio_path,
                "last_audio_duration_ms": self.last_audio_duration_ms,
                "last_audio_provider": self.last_audio_provider,
                "fallback_state": self.fallback_state,
                "comment_connection_state": self.comment_connection_state,
                "comment_reply_cooldown_seconds": self.comment_reply_cooldown_seconds,
                "last_comment_reply_at": self.last_comment_reply_at,
                "last_comment_intent_action": self.last_comment_intent_action,
                "last_comment_skip_reason": self.last_comment_skip_reason,
                "comment_intent_skip_count": self.comment_intent_skip_count,
                "comment_queue_size": len(self.comment_queue),
                "comment_queue_paused": self.comment_queue_paused,
                "comment_queue_worker_active": self.comment_queue_worker_active,
                "comment_queue_received_count": self.comment_queue_received_count,
                "comment_queue_processed_count": self.comment_queue_processed_count,
                "comment_queue_dropped_count": self.comment_queue_dropped_count,
                "comment_queue_cleared_count": self.comment_queue_cleared_count,
                "comment_queue_preview": [
                    item.to_dict() for _, _, item in sorted(self.comment_queue)[:5]
                ],
                "danmaku_provider": self.danmaku_config.provider,
                "danmaku_live_id": self.danmaku_config.live_id,
                "live_task_state": self.live_task_state,
                "live_task_deal_id": self.live_task_deal_id,
                "live_task_queue_size": len(self.live_task_queue),
                "live_task_last_segment_id": self.live_task_last_segment_id,
                "live_task_started_at": self.live_task_started_at,
                "live_task_loop_count": self.live_task_loop_count,
                "live_task_next_tick_at": self.live_task_next_tick_at,
                "live_task_next_tick_delay_seconds": max(0, round(self.live_task_next_tick_at - time.time(), 2)),
                "live_task_next_segment": self.live_task_queue[0].to_dict() if self.live_task_queue else None,
                "event_log_path": str(self.event_log_path or ""),
                "latest_error": self.latest_error,
                "updated_at": self.updated_at,
            }

    def persisted_events(self, limit: int = 200) -> dict[str, object]:
        path = self.event_log_path
        if not path or not path.exists():
            return {"log_path": str(path or ""), "events": []}
        lines = path.read_text(encoding="utf-8").splitlines()[-max(1, limit) :]
        events: list[dict[str, object]] = []
        for line in lines:
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                events.append(data)
        return {"log_path": str(path), "events": events}

    def restore_live_task_state(self, state: dict[str, object]) -> dict[str, object]:
        queue = state.get("queue", [])
        if not isinstance(queue, list):
            queue = []
        segments = [segment for segment in queue if isinstance(segment, ScriptSegment)]
        deal_id = str(state.get("deal_id", "") or "").strip()
        task_state = str(state.get("state", "stopped") or "stopped").strip() or "stopped"
        with self._lock:
            if deal_id and deal_id not in self.deals:
                self._record_event("live_task_restore_skipped", f"Unknown persisted deal_id: {deal_id}.", "error")
                return self.status()
            self.live_task_state = task_state
            self.live_task_deal_id = deal_id if task_state == "running" else ""
            self.active_deal_id = deal_id if deal_id in self.deals else self.active_deal_id
            self.live_task_queue = segments if task_state == "running" else []
            self.live_task_last_segment_id = str(state.get("last_segment_id", "") or "")
            self.live_task_started_at = float(state.get("started_at", 0) or 0)
            self.live_task_loop_count = int(state.get("loop_count", 0) or 0)
            self.live_task_next_tick_at = float(state.get("next_tick_at", 0) or 0)
            self.updated_at = time.time()
            if task_state == "running":
                self._record_event(
                    "live_task_restored",
                    f"Live task restored for {deal_id}.",
                    details={"deal_id": deal_id, "remaining": len(self.live_task_queue)},
                )
            return self.status()

    def _record_event(
        self,
        event_type: str,
        message: str,
        level: str = "info",
        details: dict[str, object] | None = None,
    ) -> None:
        self._event_seq += 1
        self.events.append(
            LiveEvent(
                self._event_seq,
                event_type,
                message,
                level,
                time.time(),
                details or {},
            )
        )
        self.events = self.events[-self.max_events :]
        if self.event_log_path:
            self.event_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.event_log_path.open("a", encoding="utf-8") as log_file:
                log_file.write(json.dumps(self.events[-1].to_dict(), ensure_ascii=False) + "\n")

    def _persist_live_task_state(self) -> None:
        if not self.live_state_db_path:
            return
        db = LiveDatabase(self.live_state_db_path)
        try:
            db.initialize()
            db.save_live_task_state(
                state=self.live_task_state,
                deal_id=self.live_task_deal_id,
                queue=list(self.live_task_queue),
                last_segment_id=self.live_task_last_segment_id,
                started_at=self.live_task_started_at,
                loop_count=self.live_task_loop_count,
                next_tick_at=self.live_task_next_tick_at,
            )
        finally:
            db.close()

    def _restore_comment_queue(self) -> None:
        if not self.live_state_db_path or not self.live_state_db_path.exists():
            return
        db = LiveDatabase(self.live_state_db_path)
        try:
            db.initialize()
            pending = db.list_pending_comments()
        finally:
            db.close()
        with self._lock:
            self.comment_queue = []
            for row in pending:
                queue_id = int(row["queue_id"])
                item = QueuedLiveComment(
                    queue_id,
                    str(row["author"]),
                    str(row["text"]),
                    str(row["action"]),
                    str(row["target_deal_id"]),
                    int(row["priority"]),
                    float(row["created_at"]),
                )
                heapq.heappush(self.comment_queue, (-item.priority, item.queue_id, item))
                self._comment_queue_seq = max(self._comment_queue_seq, queue_id)
            if pending:
                self._record_event(
                    "comment_queue_restored",
                    f"Comment queue restored: {len(pending)} pending.",
                    details={"pending": len(pending)},
                )

    def _persist_queued_comment(self, item: QueuedLiveComment) -> None:
        if not self.live_state_db_path:
            return
        db = LiveDatabase(self.live_state_db_path)
        try:
            db.initialize()
            db.enqueue_comment(
                queue_id=item.queue_id,
                author=item.author,
                text=item.text,
                action=item.action,
                target_deal_id=item.target_deal_id,
                priority=item.priority,
                created_at=item.created_at,
            )
        finally:
            db.close()

    def _mark_queued_comment_processed(self, queue_id: int) -> None:
        if not self.live_state_db_path:
            return
        db = LiveDatabase(self.live_state_db_path)
        try:
            db.initialize()
            db.mark_comment_processed(queue_id)
        finally:
            db.close()

    def _clear_persisted_comment_queue(self) -> int:
        if not self.live_state_db_path:
            return 0
        db = LiveDatabase(self.live_state_db_path)
        try:
            db.initialize()
            return db.clear_pending_comments()
        finally:
            db.close()

    def switch_deal(self, deal_id: str) -> dict[str, object]:
        deal_id = deal_id.strip()
        with self._lock:
            if deal_id not in self.deals:
                self.latest_error = f"Unknown deal_id: {deal_id}"
                self._record_event("deal_switch_failed", self.latest_error, "error", {"deal_id": deal_id})
                raise KeyError(self.latest_error)
            self.active_deal_id = deal_id
            self._record_event("deal_switched", f"Active deal switched to {deal_id}.", details={"deal_id": deal_id})
            deal = self.deals[deal_id]
            self.current_text = f"已切换到{deal.merchant_name}的{deal.title}。"
            self.latest_error = ""
            self.updated_at = time.time()
            return self.status()

    def upsert_deal(self, deal: Deal) -> dict[str, object]:
        with self._lock:
            self.deals[deal.deal_id] = deal
            if not self.active_deal_id:
                self.active_deal_id = deal.deal_id
            self.latest_error = ""
            self.updated_at = time.time()
            self._record_event(
                "deal_saved",
                f"Deal saved: {deal.deal_id}.",
                details={"deal_id": deal.deal_id, "title": deal.title},
            )
            return {"deal": self._deal_to_dict(deal), "status": self.status()}

    def upsert_deals(self, deals: list[Deal]) -> dict[str, object]:
        if not deals:
            raise ValueError("At least one deal is required.")
        with self._lock:
            for deal in deals:
                self.deals[deal.deal_id] = deal
            if self.active_deal_id not in self.deals:
                self.active_deal_id = deals[0].deal_id
            self.latest_error = ""
            self.updated_at = time.time()
            deal_ids = [deal.deal_id for deal in deals]
            self._record_event(
                "deals_imported",
                f"Deals imported: {len(deals)}.",
                details={"deal_ids": deal_ids},
            )
            return {
                "imported_count": len(deals),
                "deal_ids": deal_ids,
                "deals": [self._deal_to_dict(deal) for deal in deals],
                "status": self.status(),
            }

    def add_comment(self, text: str, author: str = "观众") -> dict[str, object]:
        text = text.strip()
        author = author.strip() or "观众"
        if not text:
            raise ValueError("Comment text is empty.")
        with self._lock:
            self._comment_seq += 1
            self.comments.append(LiveComment(self._comment_seq, author, text, time.time()))
            self.comments = self.comments[-self.max_comments :]
            self.latest_error = ""
            self.updated_at = time.time()
            self._record_event("comment_received", "Live comment received.", details={"author": author, "text": text})
            return self.status()

    def ingest_live_comment(self, author: str, text: str) -> dict[str, object]:
        return self.enqueue_live_comment(text=text, author=author)

    def enqueue_live_comment(self, text: str, author: str = "观众") -> dict[str, object]:
        text = text.strip()
        author = author.strip() or "观众"
        if not text:
            raise ValueError("Comment text is empty.")
        intent = classify_comment(text)
        with self._lock:
            if len(self.comment_queue) >= self.max_comment_queue_size:
                self.comment_queue_dropped_count += 1
                self._record_event(
                    "comment_queue_dropped",
                    f"Comment queue full; dropped intent: {intent.action}.",
                    "error",
                    {"author": author, "text": text, "action": intent.action},
                )
                status = self.status()
                return self._with_intent_result(status, intent, handled=False, skip_reason="queue_full", queued=False)
            self._comment_queue_seq += 1
            item = QueuedLiveComment(
                self._comment_queue_seq,
                author,
                text,
                intent.action,
                intent.target_deal_id,
                intent.priority,
                time.time(),
            )
            heapq.heappush(self.comment_queue, (-intent.priority, item.queue_id, item))
            self.comment_queue_received_count += 1
            self.updated_at = time.time()
            self._persist_queued_comment(item)
            self._record_event(
                "comment_queued",
                f"Comment queued: {intent.action}.",
                details={"queue_id": item.queue_id, "author": author, "action": intent.action},
            )
            status = self.status()
        if self.comment_queue_auto_start and not self.comment_queue_paused:
            self._ensure_comment_queue_worker()
        return self._with_intent_result(status, intent, handled=False, queued=True)

    def pause_comment_queue(self) -> dict[str, object]:
        with self._lock:
            self.comment_queue_paused = True
            self.updated_at = time.time()
            self._record_event("comment_queue_paused", "Comment queue paused.")
            return self.status()

    def resume_comment_queue(self) -> dict[str, object]:
        with self._lock:
            self.comment_queue_paused = False
            self.updated_at = time.time()
            self._record_event("comment_queue_resumed", "Comment queue resumed.")
            status = self.status()
        if self.comment_queue_auto_start:
            self._ensure_comment_queue_worker()
        return status

    def clear_comment_queue(self) -> dict[str, object]:
        with self._lock:
            cleared = len(self.comment_queue)
            self.comment_queue = []
            self.comment_queue_cleared_count += cleared
            self.updated_at = time.time()
        cleared_from_db = self._clear_persisted_comment_queue()
        with self._lock:
            if cleared_from_db > cleared:
                self.comment_queue_cleared_count += cleared_from_db - cleared
            self._record_event(
                "comment_queue_cleared",
                f"Comment queue cleared: {max(cleared, cleared_from_db)} pending.",
                details={"memory_count": cleared, "database_count": cleared_from_db},
            )
            return self.status()

    def process_next_queued_comment(self) -> dict[str, object]:
        with self._lock:
            if not self.comment_queue:
                return self.status()
            if self.comment_queue_paused:
                return self.status()
            _, _, item = heapq.heappop(self.comment_queue)
            self.updated_at = time.time()
        result = self.handle_live_comment(text=item.text, author=item.author)
        with self._lock:
            self._mark_queued_comment_processed(item.queue_id)
            self.comment_queue_processed_count += 1
            self.updated_at = time.time()
            self._record_event(
                "comment_queue_processed",
                f"Queued comment processed: {item.action}.",
                details={"queue_id": item.queue_id, "action": item.action, "author": item.author},
            )
            status = self.status()
        return {**status, "intent": result.get("intent", {})}

    def _ensure_comment_queue_worker(self) -> None:
        with self._lock:
            if self.comment_queue_worker_active:
                return
            self.comment_queue_worker_active = True
        worker = threading.Thread(target=self._run_comment_queue_worker, name="comment-queue-worker", daemon=True)
        worker.start()

    def _run_comment_queue_worker(self) -> None:
        try:
            while True:
                with self._lock:
                    if self.comment_queue_paused or not self.comment_queue:
                        break
                try:
                    self.process_next_queued_comment()
                except Exception as exc:  # pragma: no cover - guarded by runtime event log in production
                    self.set_latest_error(f"Queued comment failed: {exc}")
        finally:
            restart_needed = False
            with self._lock:
                self.comment_queue_worker_active = False
                restart_needed = bool(self.comment_queue) and self.comment_queue_auto_start and not self.comment_queue_paused
                self.updated_at = time.time()
            if restart_needed:
                self._ensure_comment_queue_worker()

    def handle_live_comment(self, text: str, author: str = "观众") -> dict[str, object]:
        self.add_comment(text, author)
        intent = classify_comment(text)
        speech_text = ""
        handled = True
        skip_reason = ""

        if intent.action == "switch_product" and intent.target_deal_id:
            status = self.switch_deal(intent.target_deal_id)
            speech_text = str(status.get("current_text", ""))
        elif intent.action == "next_product":
            status = self.switch_deal(self._next_enabled_deal_id())
            speech_text = str(status.get("current_text", ""))
        else:
            cooldown = self._comment_cooldown_remaining(intent.priority)
            if cooldown > 0:
                handled = False
                skip_reason = "cooldown"
                with self._lock:
                    self.comment_intent_skip_count += 1
                    self.last_comment_intent_action = intent.action
                    self.last_comment_skip_reason = skip_reason
                    self.updated_at = time.time()
                    self._record_event(
                        "comment_intent_skipped",
                        f"Comment intent skipped: {intent.action}.",
                        details={
                            "author": author,
                            "text": text,
                            "action": intent.action,
                            "skip_reason": skip_reason,
                            "cooldown_remaining_seconds": round(cooldown, 2),
                        },
                    )
                    status = self.status()
                return self._with_intent_result(status, intent, handled=handled, skip_reason=skip_reason)
            with self._lock:
                deal = self.deals[self.active_deal_id]
            speech_text = self._build_comment_reply(intent.action, deal)
            status = self.speak(speech_text)

        with self._lock:
            self._record_event(
                "comment_intent_handled",
                f"Comment intent handled: {intent.action}.",
                details={
                    "author": author,
                    "text": text,
                    "action": intent.action,
                    "target_deal_id": intent.target_deal_id,
                },
            )
            if handled:
                if intent.priority < 80:
                    self.last_comment_reply_at = time.time()
                self.last_comment_intent_action = intent.action
                self.last_comment_skip_reason = ""
                self.updated_at = time.time()
        if speech_text and intent.action in {"switch_product", "next_product"}:
            status = self.speak(speech_text)
        return self._with_intent_result(status, intent, handled=handled, skip_reason=skip_reason)

    def _comment_cooldown_remaining(self, intent_priority: int) -> float:
        if intent_priority >= 80:
            return 0.0
        with self._lock:
            elapsed = time.time() - self.last_comment_reply_at
            return max(0.0, self.comment_reply_cooldown_seconds - elapsed)

    @staticmethod
    def _with_intent_result(
        status: dict[str, object],
        intent,
        handled: bool,
        skip_reason: str = "",
        queued: bool = False,
    ) -> dict[str, object]:
        return {
            **status,
            "intent": {
                "action": intent.action,
                "target_deal_id": intent.target_deal_id,
                "priority": intent.priority,
                "raw_text": intent.raw_text,
                "handled": handled,
                "skip_reason": skip_reason,
                "queued": queued,
            },
        }

    def _next_enabled_deal_id(self) -> str:
        with self._lock:
            deals = [deal for deal in self.deals.values() if deal.enabled] or list(self.deals.values())
            ordered = sorted(deals, key=lambda deal: (-deal.live_priority, deal.deal_id))
            deal_ids = [deal.deal_id for deal in ordered]
            if not deal_ids:
                raise ValueError("No deals are available.")
            if self.active_deal_id not in deal_ids:
                return deal_ids[0]
            return deal_ids[(deal_ids.index(self.active_deal_id) + 1) % len(deal_ids)]

    def _build_comment_reply(self, action: str, deal: Deal) -> str:
        name = f"{deal.merchant_name}{deal.title}".strip() or deal.deal_id
        if action == "answer_price":
            return _join_reply_parts([f"{name}，直播价{deal.price}。", f"原价{deal.original_price}。", deal.discount_info])
        if action == "answer_discount":
            return _join_reply_parts([f"{name}当前优惠是：{deal.discount_info}。", f"直播价{deal.price}。"])
        if action == "answer_purchase":
            return _join_reply_parts([f"{name}在直播间商品入口下单即可。", deal.reservation_required])
        if action == "answer_people":
            return _join_reply_parts([f"{name}适合{deal.target_people}。", deal.package_items])
        if action == "answer_location":
            return _join_reply_parts([f"门店在{deal.business_area}，地址是{deal.address}。", deal.parking])
        if action == "answer_valid_time":
            return _join_reply_parts([f"有效期规则是：{deal.valid_time}。", deal.holiday_policy])
        if action == "answer_refund":
            return _join_reply_parts([f"退款规则是：{deal.refund_policy}。", deal.reservation_required])
        return _join_reply_parts([f"这款是{name}。", deal.highlights, f"直播价{deal.price}。"])

    def configure_danmaku(self, config: F2DanmakuConfig) -> dict[str, object]:
        with self._lock:
            if self.danmaku_client and self.danmaku_client.running:
                self.danmaku_client.stop()
            self.danmaku_config = config
            self.danmaku_client = None
            self.comment_connection_state = config.connection_state
            self.latest_error = ""
            self.updated_at = time.time()
            self._record_event(
                "danmaku_configured",
                f"Danmaku provider set to {config.provider}.",
                details={"provider": config.provider, "live_id": config.live_id},
            )
            return self.status()

    def start_danmaku(self) -> dict[str, object]:
        with self._lock:
            config = self.danmaku_config
            if not config.enabled:
                raise ValueError("F2 danmaku is not enabled.")
            if not config.live_id:
                raise ValueError("DOUYIN_LIVE_ID is required.")
            if self.danmaku_client and self.danmaku_client.running:
                self.comment_connection_state = "f2-running"
                return self.status()
            self.danmaku_client = F2DouyinDanmakuClient(
                config,
                on_comment=lambda comment: self.ingest_live_comment(comment.author, comment.text),
                on_state=self.set_comment_connection_state,
                on_error=self.set_latest_error,
            )
            self.danmaku_client.start()
            self.comment_connection_state = "f2-starting"
            self.latest_error = ""
            self.updated_at = time.time()
            return self.status()

    def stop_danmaku(self) -> dict[str, object]:
        with self._lock:
            if self.danmaku_client:
                self.danmaku_client.stop()
            self.comment_connection_state = self.danmaku_config.connection_state
            self.updated_at = time.time()
            return self.status()

    def set_comment_connection_state(self, state: str) -> dict[str, object]:
        with self._lock:
            self.comment_connection_state = state.strip() or self.comment_connection_state
            self.updated_at = time.time()
            return self.status()

    def set_latest_error(self, message: str) -> dict[str, object]:
        with self._lock:
            self.latest_error = message.strip()
            self.updated_at = time.time()
            if self.latest_error:
                self._record_event("runtime_error", self.latest_error, "error")
            return self.status()

    def start_live_task(self, deal_id: str, segments: list[ScriptSegment]) -> dict[str, object]:
        deal_id = deal_id.strip()
        if not segments:
            raise ValueError("Live task requires at least one script segment.")
        with self._lock:
            if deal_id not in self.deals:
                self.latest_error = f"Unknown deal_id: {deal_id}"
                self._record_event("live_task_start_failed", self.latest_error, "error", {"deal_id": deal_id})
                raise KeyError(self.latest_error)
            self.active_deal_id = deal_id
            self.live_task_state = "running"
            self.live_task_deal_id = deal_id
            self.live_task_queue = list(segments)
            self.live_task_last_segment_id = ""
            self.live_task_started_at = time.time()
            self.live_task_next_tick_at = 0.0
            self.latest_error = ""
            self.updated_at = time.time()
            self._record_event(
                "live_task_started",
                f"Live task started for {deal_id}.",
                details={"deal_id": deal_id, "segments": len(segments)},
            )
            self._persist_live_task_state()
            return self.status()

    def stop_live_task(self) -> dict[str, object]:
        with self._lock:
            self.live_task_state = "stopped"
            self.live_task_queue = []
            self.live_task_deal_id = ""
            self.live_task_next_tick_at = 0.0
            self.updated_at = time.time()
            self._record_event("live_task_stopped", "Live task stopped.")
            self._persist_live_task_state()
            return self.status()

    def pop_live_task_segment(self) -> ScriptSegment | None:
        with self._lock:
            if self.live_task_state != "running":
                raise ValueError("Live task is not running.")
            if not self.live_task_queue:
                return None
            segment = self.live_task_queue.pop(0)
            self.live_task_last_segment_id = segment.segment_id
            self.updated_at = time.time()
            return segment

    def mark_live_task_tick(self, segment: ScriptSegment, audio_duration_ms: int) -> dict[str, object]:
        with self._lock:
            delay_seconds = max(1.0, (audio_duration_ms / 1000.0) + 1.0)
            now = time.time()
            self.live_task_last_segment_id = segment.segment_id
            self.live_task_next_tick_at = now + delay_seconds
            self.live_task_loop_count += 1
            self.updated_at = now
            self._record_event(
                "live_task_tick",
                "Live task segment broadcast.",
                details={
                    "deal_id": segment.deal_id,
                    "segment_id": segment.segment_id,
                    "remaining": len(self.live_task_queue),
                    "audio_duration_ms": audio_duration_ms,
                    "next_tick_at": self.live_task_next_tick_at,
                },
            )
            self._persist_live_task_state()
            return self.status()

    def speak(self, text: str) -> dict[str, object]:
        text = text.strip()
        if not text:
            raise ValueError("Speak text is empty.")
        with self._lock:
            active = self.deals[self.active_deal_id]
            source_url = self.avatar_source_url
        audio = synthesize_text(text, self.audio_output_dir, file_stem=f"{active.deal_id}_{int(time.time() * 1000)}")
        with self._lock:
            self.current_text = text
            self.speaking_state = "speaking"
            self.avatar_state = "source-speaking" if self.avatar_source_url else "placeholder-speaking"
            self.avatar_command_state = "pending" if self.avatar_source_url else "not-configured"
            self.avatar_command_endpoint = ""
            self.avatar_speak_attempt_count = 0
            self.avatar_speak_retry_count = 0
            self.last_audio_path = str(audio.path)
            self.last_audio_duration_ms = audio.duration_ms
            self.last_audio_provider = audio.provider
            self.latest_error = ""
            self.updated_at = time.time()
            self._record_event(
                "speech_started",
                "Speech audio generated.",
                details={
                    "deal_id": active.deal_id,
                    "audio_path": str(audio.path),
                    "audio_duration_ms": audio.duration_ms,
                    "audio_provider": audio.provider,
                },
            )

        if not source_url:
            return self.status()

        result = None
        for attempt in range(1, self.avatar_speak_max_attempts + 1):
            result = self.avatar_client.speak(
                source_url,
                text,
                active,
                audio_path=str(audio.path),
                audio_duration_ms=audio.duration_ms,
                audio_provider=audio.provider,
            )
            with self._lock:
                self.avatar_speak_attempt_count = attempt
                self.avatar_command_endpoint = result.endpoint
                self.updated_at = time.time()
            if result.ok:
                break
            if attempt < self.avatar_speak_max_attempts:
                with self._lock:
                    self.avatar_speak_retry_count += 1
                    self.latest_error = f"Avatar speak attempt {attempt} failed via {result.endpoint}: {result.error}"
                    self._record_event(
                        "avatar_speak_retry",
                        self.latest_error,
                        "warning",
                        {
                            "endpoint": result.endpoint,
                            "attempt": attempt,
                            "next_attempt": attempt + 1,
                            "max_attempts": self.avatar_speak_max_attempts,
                        },
                    )
                if self.avatar_speak_retry_delay_seconds > 0:
                    time.sleep(self.avatar_speak_retry_delay_seconds)

        assert result is not None
        with self._lock:
            self.avatar_command_endpoint = result.endpoint
            if result.ok:
                self.avatar_command_state = "sent"
                self.avatar_state = "source-speaking"
                self.latest_error = ""
                response = result.response or {}
                self.avatar_job_id = str(response.get("job_id", ""))
                self.avatar_job_status_url = str(response.get("status_url", ""))
                self.avatar_job_state = "accepted" if self.avatar_job_id or self.avatar_job_status_url else ""
                self.avatar_job_output_video = ""
                self.avatar_job_updated_at = time.time() if self.avatar_job_state else 0.0
                self._record_event(
                    "avatar_speak_sent",
                    "Avatar speak command sent.",
                    details={
                        "endpoint": result.endpoint,
                        "deal_id": active.deal_id,
                        "job_id": self.avatar_job_id,
                        "status_url": self.avatar_job_status_url,
                    },
                )
            else:
                self.avatar_command_state = "failed"
                self.avatar_state = "source-error"
                self.latest_error = f"Avatar speak failed via {result.endpoint}: {result.error}"
                self._record_event("avatar_speak_failed", self.latest_error, "error", {"endpoint": result.endpoint})
            self.updated_at = time.time()
            return self.status()

    def set_fallback(self, enabled: bool) -> dict[str, object]:
        with self._lock:
            self.fallback_state = "active" if enabled else "off"
            if enabled:
                self.avatar_state = "fallback"
            else:
                self.avatar_state = "source-ready" if self.avatar_source_url else "placeholder-ready"
            self.latest_error = ""
            self.updated_at = time.time()
            return self.status()

    def set_avatar_source(self, source_url: str) -> dict[str, object]:
        source_url = source_url.strip()
        if source_url and not source_url.startswith(("http://", "https://")):
            raise ValueError("Avatar source URL must start with http:// or https://.")
        with self._lock:
            self.avatar_source_url = source_url
            self.avatar_state = "source-ready" if source_url else "placeholder-ready"
            self.avatar_command_state = "idle" if source_url else "not-configured"
            self.avatar_command_endpoint = ""
            self.latest_error = ""
            self.updated_at = time.time()
            return self.status()

    def check_avatar_health(self) -> dict[str, object]:
        with self._lock:
            source_url = self.avatar_source_url
        if not source_url:
            raise ValueError("Avatar source URL is not configured.")

        result = self.avatar_client.health(source_url)
        with self._lock:
            self.avatar_command_endpoint = result.endpoint
            response = result.response or {}
            avatar_ready = response.get("ready", True)
            if result.ok and avatar_ready is not False:
                self.avatar_command_state = "healthy"
                self.avatar_state = "source-ready"
                self.latest_error = ""
            else:
                self.avatar_command_state = "unhealthy"
                self.avatar_state = "source-error"
                if result.error:
                    self.latest_error = f"Avatar health failed via {result.endpoint}: {result.error}"
                else:
                    missing = response.get("missing_model_files", [])
                    self.latest_error = f"Avatar service is not ready via {result.endpoint}: {missing}"
            self.updated_at = time.time()
            return self.status()

    def refresh_avatar_job_status(self) -> dict[str, object]:
        with self._lock:
            status_url = self.avatar_job_status_url
        if not status_url:
            raise ValueError("Avatar job status URL is not available.")

        result = self.avatar_client.get_status_url(status_url)
        with self._lock:
            self.avatar_command_endpoint = result.endpoint
            if result.ok:
                response = result.response or {}
                self.avatar_job_state = str(response.get("status", response.get("state", "")) or "unknown")
                self.avatar_job_output_video = str(response.get("output_video", response.get("latest_video_url", "")) or "")
                self.avatar_job_updated_at = time.time()
                self.latest_error = ""
                self._record_event(
                    "avatar_job_status",
                    f"Avatar job status: {self.avatar_job_state}.",
                    details={"job_id": self.avatar_job_id, "status_url": status_url},
                )
            else:
                self.avatar_job_state = "status-error"
                self.avatar_job_updated_at = time.time()
                self.latest_error = f"Avatar job status failed via {result.endpoint}: {result.error}"
                self._record_event("avatar_job_status_failed", self.latest_error, "error", {"status_url": status_url})
            self.updated_at = time.time()
            return self.status()

    @staticmethod
    def _deal_to_dict(deal: Deal) -> dict[str, str]:
        return {
            "deal_id": deal.deal_id,
            "merchant_name": deal.merchant_name,
            "title": deal.title,
            "price": deal.price,
            "original_price": deal.original_price,
            "package_items": deal.package_items,
            "address": deal.address,
            "business_area": deal.business_area,
            "valid_time": deal.valid_time,
            "reservation_required": deal.reservation_required,
            "holiday_policy": deal.holiday_policy,
            "refund_policy": deal.refund_policy,
            "parking": deal.parking,
            "phone": deal.phone,
            "highlights": deal.highlights,
            "forbidden_terms": deal.forbidden_terms,
            "faq_json": deal.faq_json,
            "image_paths": deal.image_paths,
            "video_paths": deal.video_paths,
            "category": deal.category,
            "description": deal.description,
            "discount_info": deal.discount_info,
            "target_people": deal.target_people,
            "live_priority": deal.live_priority,
            "enabled": deal.enabled,
        }


class RealtimeHandler(BaseHTTPRequestHandler):
    runtime: LiveRuntime
    admin_token: str = ""
    db_path: Path | None = None
    project_root: Path

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path.startswith("/api/") and not self._is_authorized():
            self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
            return
        if path == "/":
            self._redirect("/console")
        elif path == "/console":
            self._send_html(render_console())
        elif path == "/obs/card":
            self._send_html(render_obs_card(self.runtime.status()))
        elif path == "/obs/avatar":
            self._send_html(render_obs_avatar(self.runtime.status()))
        elif path == "/obs/program":
            self._send_html(render_obs_program(self.runtime.status()))
        elif path == "/obs/status":
            self._send_html(render_obs_status(self.runtime.status()))
        elif path.startswith("/media/"):
            self._send_media(path)
        elif path == "/api/deals":
            self._send_json({"deals": self.runtime.list_deals()})
        elif path == "/api/status":
            self._send_json(self.runtime.status())
        elif path == "/api/logs/events":
            self._send_json(self.runtime.persisted_events())
        else:
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path.startswith("/api/") and not self._is_authorized():
            self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
            return
        try:
            payload = self._read_payload()
            if path == "/api/deals/switch":
                self._send_json(self.runtime.switch_deal(str(payload.get("deal_id", ""))))
            elif path == "/api/deals/upsert":
                self._send_json(self._upsert_deal(payload))
            elif path == "/api/deals/import":
                self._send_json(self._import_deals(payload))
            elif path == "/api/deals/media":
                self._send_json(self._upload_deal_media(payload))
            elif path == "/api/comments/mock":
                self._send_json(
                    self.runtime.add_comment(
                        str(payload.get("text", "")),
                        str(payload.get("author", "观众")),
                    )
                )
            elif path == "/api/comments/handle":
                self._send_json(self._handle_comment(payload))
            elif path == "/api/comments/queue/pause":
                self._send_json(self.runtime.pause_comment_queue())
            elif path == "/api/comments/queue/resume":
                self._send_json(self.runtime.resume_comment_queue())
            elif path == "/api/comments/queue/clear":
                self._send_json(self.runtime.clear_comment_queue())
            elif path == "/api/danmaku/config":
                self._send_json(self.runtime.configure_danmaku(_danmaku_config_from_payload(payload)))
            elif path == "/api/danmaku/start":
                self._send_json(self.runtime.start_danmaku())
            elif path == "/api/danmaku/stop":
                self._send_json(self.runtime.stop_danmaku())
            elif path == "/api/live/start":
                deal_id = str(payload.get("deal_id", "")) or str(self.runtime.status()["active_deal_id"])
                self._send_json(self.runtime.start_live_task(deal_id, self._load_script_segments(deal_id)))
            elif path == "/api/live/tick":
                self._send_json(self._tick_live_task())
            elif path == "/api/live/stop":
                self._send_json(self.runtime.stop_live_task())
            elif path == "/api/speak":
                self._send_json(self.runtime.speak(str(payload.get("text", ""))))
            elif path == "/api/fallback/on":
                self._send_json(self.runtime.set_fallback(True))
            elif path == "/api/fallback/off":
                self._send_json(self.runtime.set_fallback(False))
            elif path == "/api/avatar/source":
                self._send_json(self.runtime.set_avatar_source(str(payload.get("source_url", ""))))
            elif path == "/api/avatar/health":
                self._send_json(self.runtime.check_avatar_health())
            elif path == "/api/avatar/job/status":
                self._send_json(self.runtime.refresh_avatar_job_status())
            elif path == "/api/rtmp/plan":
                self._send_json(self._rtmp_plan(payload))
            elif path == "/api/scripts/generate":
                self._send_json(self._generate_script(payload))
            else:
                self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except (KeyError, ValueError) as error:
            self._send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)

    def log_message(self, format: str, *args: object) -> None:
        return

    def _is_authorized(self) -> bool:
        if not self.admin_token:
            return True
        header_token = self.headers.get("X-Admin-Token", "")
        query_token = parse_qs(urlparse(self.path).query).get("token", [""])[-1]
        supplied = header_token or query_token
        return hmac.compare_digest(supplied, self.admin_token)

    def _read_payload(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        content_type = self.headers.get("Content-Type", "")
        if "application/json" in content_type:
            return json.loads(raw or "{}")
        parsed = parse_qs(raw)
        return {key: values[-1] for key, values in parsed.items()}

    def _send_json(self, data: dict[str, object], status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_media(self, path: str) -> None:
        relative = unquote(path.removeprefix("/media/")).replace("\\", "/")
        if not relative or relative.startswith("/") or ".." in Path(relative).parts:
            self._send_json({"error": "invalid media path"}, HTTPStatus.BAD_REQUEST)
            return
        media_root = (self.project_root / "data" / "uploads").resolve()
        file_path = (media_root / relative).resolve()
        if media_root not in file_path.parents and file_path != media_root:
            self._send_json({"error": "invalid media path"}, HTTPStatus.BAD_REQUEST)
            return
        if not file_path.exists() or not file_path.is_file():
            self._send_json({"error": "media not found"}, HTTPStatus.NOT_FOUND)
            return
        body = file_path.read_bytes()
        content_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _generate_script(self, payload: dict[str, object]) -> dict[str, object]:
        if self.db_path is None:
            raise ValueError("Script generation cache requires a database path.")
        db = LiveDatabase(self.db_path)
        try:
            db.initialize()
            script = ScriptService(db).generate_for_deal(str(payload.get("deal_id", "")))
            return {
                "script_id": script.script_id,
                "deal_id": script.deal_id,
                "template_version": script.template_version,
                "segments": [segment.to_dict() for segment in script.segments],
                "created_at": script.created_at,
            }
        finally:
            db.close()

    def _upsert_deal(self, payload: dict[str, object]) -> dict[str, object]:
        if self.db_path is None:
            raise ValueError("Deal editing requires a database path.")
        deal = _deal_from_payload(payload, self._existing_deal(str(payload.get("deal_id", ""))))
        db = LiveDatabase(self.db_path)
        try:
            db.initialize()
            db.upsert_deals([deal])
        finally:
            db.close()
        return self.runtime.upsert_deal(deal)

    def _import_deals(self, payload: dict[str, object]) -> dict[str, object]:
        if self.db_path is None:
            raise ValueError("Deal import requires a database path.")
        rows = _deal_import_rows(payload)
        deals = [_deal_from_payload(row, self._existing_deal(str(row.get("deal_id", "")))) for row in rows]
        db = LiveDatabase(self.db_path)
        try:
            db.initialize()
            db.upsert_deals(deals)
        finally:
            db.close()
        return self.runtime.upsert_deals(deals)

    def _upload_deal_media(self, payload: dict[str, object]) -> dict[str, object]:
        if self.db_path is None:
            raise ValueError("Deal media upload requires a database path.")
        deal_id = str(payload.get("deal_id", "")).strip()
        if not deal_id:
            raise ValueError("deal_id is required.")
        existing = self._existing_deal(deal_id)
        if existing is None:
            raise ValueError(f"Unknown deal_id: {deal_id}")
        kind = str(payload.get("kind", "image")).strip().lower()
        if kind not in {"image", "video"}:
            raise ValueError("kind must be image or video.")
        filename = _safe_filename(str(payload.get("filename", "")))
        suffix = Path(filename).suffix.lower()
        allowed = {".png", ".jpg", ".jpeg", ".webp", ".gif"} if kind == "image" else {".mp4", ".webm", ".mov"}
        if suffix not in allowed:
            raise ValueError(f"Unsupported {kind} extension: {suffix}")
        content_base64 = str(payload.get("content_base64", "")).split(",", 1)[-1]
        try:
            body = base64.b64decode(content_base64, validate=True)
        except ValueError as error:
            raise ValueError("content_base64 is invalid.") from error
        if not body:
            raise ValueError("media file is empty.")
        if len(body) > 15 * 1024 * 1024:
            raise ValueError("media file is too large.")
        media_dir = self.project_root / "data" / "uploads" / "deals" / deal_id
        media_dir.mkdir(parents=True, exist_ok=True)
        file_path = media_dir / filename
        file_path.write_bytes(body)
        media_url = f"/media/deals/{deal_id}/{filename}"
        if kind == "image":
            updated = replace(existing, image_paths=_append_path(existing.image_paths, media_url))
        else:
            updated = replace(existing, video_paths=_append_path(existing.video_paths, media_url))
        db = LiveDatabase(self.db_path)
        try:
            db.initialize()
            db.upsert_deals([updated])
        finally:
            db.close()
        saved = self.runtime.upsert_deal(updated)
        return {"media_url": media_url, "deal": saved["deal"]}

    def _existing_deal(self, deal_id: str) -> Deal | None:
        deal_id = deal_id.strip()
        if not deal_id:
            return None
        for deal in self.runtime.list_deals():
            if str(deal.get("deal_id", "")) == deal_id:
                return Deal.from_row(deal)
        return None

    def _load_script_segments(self, deal_id: str) -> list[ScriptSegment]:
        if self.db_path is None:
            raise ValueError("Live task requires a database path.")
        db = LiveDatabase(self.db_path)
        try:
            db.initialize()
            return ScriptService(db).generate_for_deal(deal_id).segments
        finally:
            db.close()

    def _rtmp_plan(self, payload: dict[str, object]) -> dict[str, object]:
        enabled = _payload_bool(payload.get("enabled", True))
        mapping = {
            "RTMP_ENABLED": "true" if enabled else "false",
            "RTMP_BASE_URL": str(payload.get("base_url", "")),
            "RTMP_STREAM_KEY": str(payload.get("stream_key", "")),
            "RTMP_URL": str(payload.get("url", "")),
            "RTMP_CAPTURE_MODE": str(payload.get("capture_mode", "gdigrab")),
            "RTMP_CAPTURE_TARGET": str(payload.get("capture_target", "")),
            "RTMP_AUDIO_SOURCE": str(payload.get("audio_source", "")),
            "FFMPEG_PATH": str(payload.get("ffmpeg_path", "ffmpeg")),
        }
        config = Live247Config.from_mapping(mapping)
        return build_rtmp_diagnostics(config, obs_program_url="/obs/program")

    def _tick_live_task(self) -> dict[str, object]:
        status = self.runtime.status()
        if status["live_task_state"] != "running":
            raise ValueError("Live task is not running.")
        if not _avatar_job_ready(status):
            status = self.runtime.refresh_avatar_job_status()
            if not _avatar_job_ready(status):
                raise ValueError(f"Avatar job is not ready: {status['avatar_job_state']}")
        if int(status["live_task_queue_size"]) <= 0:
            next_deal_id = self._next_deal_id(str(status["active_deal_id"]))
            self.runtime.start_live_task(next_deal_id, self._load_script_segments(next_deal_id))

        segment = self.runtime.pop_live_task_segment()
        if segment is None:
            raise ValueError("Live task has no script segment to broadcast.")
        speech_status = self.runtime.speak(segment.text)
        return self.runtime.mark_live_task_tick(segment, int(speech_status.get("last_audio_duration_ms", 0)))

    def _next_deal_id(self, current_deal_id: str) -> str:
        deals = self.runtime.list_deals()
        enabled_deals = [deal for deal in deals if deal.get("enabled", True)]
        ordered_deals = sorted(
            enabled_deals or deals,
            key=lambda deal: (-_payload_int(deal.get("live_priority", 0), 0), str(deal.get("deal_id", ""))),
        )
        deal_ids = [str(deal["deal_id"]) for deal in ordered_deals]
        if not deal_ids:
            raise ValueError("No deals are available.")
        if current_deal_id not in deal_ids:
            return deal_ids[0]
        return deal_ids[(deal_ids.index(current_deal_id) + 1) % len(deal_ids)]

    def _handle_comment(self, payload: dict[str, object]) -> dict[str, object]:
        text = str(payload.get("text", ""))
        author = str(payload.get("author", "观众"))
        return self.runtime.handle_live_comment(text=text, author=author)

    def _switch_to_next_deal(self) -> dict[str, object]:
        status = self.runtime.status()
        current = str(status["active_deal_id"])
        deal_ids = [str(deal["deal_id"]) for deal in self.runtime.list_deals()]
        if current not in deal_ids or not deal_ids:
            return status
        next_index = (deal_ids.index(current) + 1) % len(deal_ids)
        return self.runtime.switch_deal(deal_ids[next_index])

    def _send_html(self, body: str) -> None:
        encoded = body.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _redirect(self, location: str) -> None:
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        self.end_headers()


def _join_reply_parts(parts: list[str]) -> str:
    text = "".join(part.strip() for part in parts if part and part.strip())
    return text or "收到，我先围绕当前商品继续讲解。"


def _danmaku_config_from_payload(payload: dict[str, object]) -> F2DanmakuConfig:
    enabled_raw = str(payload.get("enabled", "true")).strip().lower()
    provider = "f2" if enabled_raw in {"1", "true", "yes", "on"} else "mock"
    return F2DanmakuConfig.from_mapping(
        {
            "DANMAKU_PROVIDER": provider,
            "DOUYIN_LIVE_ID": str(payload.get("live_id", "")),
            "DOUYIN_COOKIE": str(payload.get("cookie", "")),
            "DOUYIN_USER_AGENT": str(payload.get("user_agent", "")),
            "DANMAKU_SHOW_MESSAGE": str(payload.get("show_message", "")),
        }
    )


def _avatar_job_ready(status: dict[str, object]) -> bool:
    state = str(status.get("avatar_job_state", "") or "").strip().lower()
    if not state:
        return True
    return state in {"ready", "failed", "status-error", "unknown"}


def _payload_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _safe_filename(filename: str) -> str:
    name = Path(filename.strip() or "upload.bin").name
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)


def _append_path(existing: str, media_url: str) -> str:
    paths = [part.strip() for part in re.split(r"[;\n]", existing or "") if part.strip()]
    paths = [part for part in paths if part != media_url]
    paths.append(media_url)
    return ";".join(paths)


def _deal_import_rows(payload: dict[str, object]) -> list[dict[str, object]]:
    raw_deals = payload.get("deals")
    if isinstance(raw_deals, list):
        rows = [item for item in raw_deals if isinstance(item, dict)]
        if not rows:
            raise ValueError("deals must contain at least one object.")
        return rows

    import_format = str(payload.get("format", "csv")).strip().lower()
    if import_format != "csv":
        raise ValueError("format must be csv when deals is not supplied.")
    content = str(payload.get("content", "") or "").strip()
    if not content:
        raise ValueError("content is required.")
    reader = csv.DictReader(io.StringIO(content))
    rows = [dict(row) for row in reader if any(str(value or "").strip() for value in row.values())]
    if not rows:
        raise ValueError("CSV content does not contain any deals.")
    return rows


def _deal_from_payload(payload: dict[str, object], existing: Deal | None = None) -> Deal:
    deal_id = str(payload.get("deal_id", existing.deal_id if existing else "")).strip()
    title = str(payload.get("title", existing.title if existing else "")).strip()
    merchant_name = str(payload.get("merchant_name", existing.merchant_name if existing else "")).strip()
    price = str(payload.get("price", existing.price if existing else "")).strip()
    if not deal_id:
        raise ValueError("deal_id is required.")
    if not merchant_name:
        raise ValueError("merchant_name is required.")
    if not title:
        raise ValueError("title is required.")
    if not price:
        raise ValueError("price is required.")

    def text(field: str, default: str = "") -> str:
        base = getattr(existing, field) if existing else default
        return str(payload.get(field, base) or "").strip()

    return Deal(
        deal_id=deal_id,
        merchant_name=merchant_name,
        title=title,
        price=price,
        original_price=text("original_price"),
        package_items=text("package_items"),
        address=text("address"),
        business_area=text("business_area"),
        valid_time=text("valid_time"),
        reservation_required=text("reservation_required"),
        holiday_policy=text("holiday_policy"),
        refund_policy=text("refund_policy"),
        parking=text("parking"),
        phone=text("phone"),
        highlights=text("highlights"),
        forbidden_terms=text("forbidden_terms"),
        faq_json=text("faq_json"),
        image_paths=text("image_paths"),
        video_paths=text("video_paths"),
        category=text("category", "美食团购券"),
        description=text("description"),
        discount_info=text("discount_info"),
        target_people=text("target_people"),
        live_priority=_payload_int(payload.get("live_priority", existing.live_priority if existing else 0), 0),
        enabled=_payload_bool(payload.get("enabled", existing.enabled if existing else True)),
    )


def _payload_int(value: object, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _mask_secret(value: str, secret: str) -> str:
    text = str(value)
    secret = str(secret).strip()
    if not secret:
        return text
    return text.replace(secret, "****")


def build_server(
    project_root: Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    avatar_source_url: str = "",
    db_path: Path | None = None,
    admin_token: str = "",
    danmaku_config: F2DanmakuConfig | None = None,
    event_log_path: Path | None = None,
    comment_reply_cooldown_seconds: float = 8.0,
    avatar_speak_max_attempts: int = 3,
    avatar_speak_retry_delay_seconds: float = 0.25,
) -> ThreadingHTTPServer:
    if db_path and db_path.exists():
        deals = load_deals_from_database(db_path)
        if not deals:
            deals = load_deals(project_root / "data" / "deals.csv")
    else:
        deals = load_deals(project_root / "data" / "deals.csv")
    runtime = LiveRuntime(
        deals,
        audio_output_dir=project_root / "output" / "audio" / "realtime",
        event_log_path=event_log_path or project_root / "logs" / "live_events.jsonl",
        live_state_db_path=db_path,
        comment_reply_cooldown_seconds=comment_reply_cooldown_seconds,
        avatar_speak_max_attempts=avatar_speak_max_attempts,
        avatar_speak_retry_delay_seconds=avatar_speak_retry_delay_seconds,
    )
    if db_path and db_path.exists():
        db = LiveDatabase(db_path)
        try:
            db.initialize()
            live_task_state = db.get_live_task_state()
        finally:
            db.close()
        if live_task_state:
            runtime.restore_live_task_state(live_task_state)
    if avatar_source_url:
        runtime.set_avatar_source(avatar_source_url)
    if danmaku_config:
        runtime.configure_danmaku(danmaku_config)

    class Handler(RealtimeHandler):
        pass

    Handler.runtime = runtime
    Handler.admin_token = admin_token
    Handler.db_path = db_path
    Handler.project_root = project_root
    return ThreadingHTTPServer((host, port), Handler)


def run_server(
    project_root: Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    avatar_source_url: str = "",
    db_path: Path | None = None,
    admin_token: str = "",
    danmaku_config: F2DanmakuConfig | None = None,
    comment_reply_cooldown_seconds: float = 8.0,
    avatar_speak_max_attempts: int = 3,
    avatar_speak_retry_delay_seconds: float = 0.25,
) -> None:
    server = build_server(
        project_root,
        host,
        port,
        avatar_source_url=avatar_source_url,
        db_path=db_path,
        admin_token=admin_token,
        danmaku_config=danmaku_config,
        comment_reply_cooldown_seconds=comment_reply_cooldown_seconds,
        avatar_speak_max_attempts=avatar_speak_max_attempts,
        avatar_speak_retry_delay_seconds=avatar_speak_retry_delay_seconds,
    )
    print(f"Realtime server: http://{host}:{port}/console")
    print(f"OBS program:     http://{host}:{port}/obs/program")
    print(f"OBS avatar:      http://{host}:{port}/obs/avatar")
    print(f"OBS card:        http://{host}:{port}/obs/card")
    print(f"OBS status:      http://{host}:{port}/obs/status")
    server.serve_forever()


def render_console() -> str:
    return _page(
        "AI Live Console",
        """
<main class="app-shell">
  <header class="topbar">
    <div>
      <h1>实时数字人直播控制台</h1>
      <p id="activeLine" class="muted">加载中</p>
    </div>
    <div id="statusPills" class="pills"></div>
  </header>

  <nav class="menu" aria-label="控制台菜单">
    <button class="menu-item active" type="button" data-target="overview">总览</button>
    <button class="menu-item" type="button" data-target="products">商品</button>
    <button class="menu-item" type="button" data-target="comments">弹幕</button>
    <button class="menu-item" type="button" data-target="speech">播报</button>
    <button class="menu-item" type="button" data-target="avatar">数字人</button>
    <button class="menu-item" type="button" data-target="obs">OBS</button>
    <button class="menu-item" type="button" data-target="fallback">兜底</button>
    <button class="menu-item" type="button" data-target="logs">日志</button>
    <button class="menu-item" type="button" data-target="guide">教程</button>
    <button class="menu-item" type="button" data-target="system">系统</button>
  </nav>

  <section id="overview" class="view active" aria-labelledby="overview-title">
    <h2 id="overview-title">总览</h2>
    <div class="metrics">
      <div class="metric"><span>当前商品</span><strong id="metricDeal">-</strong></div>
      <div class="metric"><span>说话状态</span><strong id="metricSpeaking">-</strong></div>
      <div class="metric"><span>数字人</span><strong id="metricAvatar">-</strong></div>
      <div class="metric"><span>弹幕连接</span><strong id="metricComment">-</strong></div>
      <div class="metric"><span>语音</span><strong id="metricAudio">-</strong></div>
    </div>
    <div class="stage-layout">
      <div class="panel stage-panel">
        <h3>数字人画面</h3>
        <iframe id="avatarPreview" title="数字人画面预览" src="/obs/avatar"></iframe>
      </div>
      <div class="panel side-panel">
        <h3>当前讲解</h3>
        <p id="currentText" class="talk-text">-</p>
        <p id="audioLine" class="muted">语音未生成</p>
        <h3>最近弹幕</h3>
        <div id="overviewComments" class="comment-list"></div>
      </div>
    </div>
  </section>

  <section id="products" class="view" aria-labelledby="products-title">
    <h2 id="products-title">商品</h2>
    <div class="panel">
      <form class="toolbar" onsubmit="switchDeal(event)">
        <label for="dealSelect">当前商品</label>
        <select id="dealSelect"></select>
        <button type="submit">切换</button>
      </form>
      <div id="dealDetail" class="detail-grid"></div>
      <form id="dealEditorForm" class="stack" onsubmit="saveDealFromForm(event)">
        <h3>保存商品资料</h3>
        <div class="detail-grid">
          <div><label for="dealEditorDealId">商品 ID</label><input id="dealEditorDealId" required /></div>
          <div><label for="dealEditorMerchant">商家</label><input id="dealEditorMerchant" required /></div>
          <div><label for="dealEditorTitle">商品名称</label><input id="dealEditorTitle" required /></div>
          <div><label for="dealEditorCategory">分类</label><input id="dealEditorCategory" value="美食团购券" /></div>
          <div><label for="dealEditorPrice">价格</label><input id="dealEditorPrice" required /></div>
          <div><label for="dealEditorOriginalPrice">原价</label><input id="dealEditorOriginalPrice" /></div>
          <div><label for="dealEditorPriority">直播优先级</label><input id="dealEditorPriority" type="number" value="0" /></div>
          <div><label for="dealEditorEnabled">是否启用</label><select id="dealEditorEnabled"><option value="true">启用</option><option value="false">停用</option></select></div>
        </div>
        <label for="dealEditorPackage">套餐内容</label>
        <textarea id="dealEditorPackage" rows="2"></textarea>
        <label for="dealEditorDescription">商品简介</label>
        <textarea id="dealEditorDescription" rows="2"></textarea>
        <label for="dealEditorHighlights">核心卖点</label>
        <textarea id="dealEditorHighlights" rows="2" placeholder="用分号分隔"></textarea>
        <div class="detail-grid">
          <div><label for="dealEditorDiscount">优惠信息</label><input id="dealEditorDiscount" /></div>
          <div><label for="dealEditorTargetPeople">适用人群</label><input id="dealEditorTargetPeople" /></div>
          <div><label for="dealEditorAddress">适用门店</label><input id="dealEditorAddress" /></div>
          <div><label for="dealEditorBusinessArea">商圈</label><input id="dealEditorBusinessArea" /></div>
          <div><label for="dealEditorValidTime">有效期</label><input id="dealEditorValidTime" /></div>
          <div><label for="dealEditorReservation">预约规则</label><input id="dealEditorReservation" /></div>
          <div><label for="dealEditorRefund">退款规则</label><input id="dealEditorRefund" /></div>
          <div><label for="dealEditorForbidden">禁用词/合规提示</label><input id="dealEditorForbidden" /></div>
        </div>
        <label for="dealImageInput">商品图片</label>
        <input id="dealImageInput" type="file" accept="image/png,image/jpeg,image/webp,image/gif" />
        <label for="dealVideoInput">商品视频</label>
        <input id="dealVideoInput" type="file" accept="video/mp4,video/webm,video/quicktime" />
        <label for="dealImportCsv">CSV batch import</label>
        <textarea id="dealImportCsv" rows="5" placeholder="deal_id,merchant_name,title,price,..."></textarea>
        <div class="toolbar">
          <button type="button" onclick="fillDealEditorFromActive()">填入当前商品</button>
          <button type="button" onclick="uploadDealImage()">上传商品图</button>
          <button type="button" onclick="uploadDealVideo()">上传商品视频</button>
          <button type="button" onclick="importDealCsv()">Import CSV</button>
          <button type="submit">保存商品</button>
        </div>
      </form>
    </div>
  </section>

  <section id="comments" class="view" aria-labelledby="comments-title">
    <h2 id="comments-title">弹幕</h2>
    <div class="panel">
      <form class="toolbar" onsubmit="comment(event)">
        <label for="commentAuthor">昵称</label>
        <input id="commentAuthor" value="观众" />
        <label for="commentText">内容</label>
        <input id="commentText" placeholder="模拟直播间弹幕" />
        <button type="submit">发送</button>
        <button type="button" onclick="handleComment()">识别并处理</button>
      </form>
      <form class="toolbar danmaku-toolbar" onsubmit="configureDanmaku(event)">
        <label for="danmakuLiveId">F2 live_id</label>
        <input id="danmakuLiveId" placeholder="抖音直播间 live_id" />
        <label for="danmakuCookie">Cookie</label>
        <input id="danmakuCookie" placeholder="可选；留空使用游客 ttwid" />
        <button type="submit">配置 F2</button>
        <button type="button" onclick="startDanmaku()">启动抓取</button>
        <button type="button" onclick="stopDanmaku()">停止</button>
      </form>
      <div class="detail-grid queue-metrics" aria-label="弹幕队列状态">
        <div><span>队列积压</span><strong id="commentQueueSize">-</strong></div>
        <div><span>暂停状态</span><strong id="commentQueuePaused">-</strong></div>
        <div><span>处理线程</span><strong id="commentQueueWorker">-</strong></div>
        <div><span>已接收</span><strong id="commentQueueReceived">-</strong></div>
        <div><span>已处理</span><strong id="commentQueueProcessed">-</strong></div>
        <div><span>已丢弃</span><strong id="commentQueueDropped">-</strong></div>
        <div><span>问答冷却</span><strong id="commentQueueCooldown">-</strong></div>
      </div>
      <div class="toolbar queue-actions">
        <button type="button" onclick="pauseCommentQueue()">暂停队列</button>
        <button type="button" onclick="resumeCommentQueue()">恢复队列</button>
        <button type="button" onclick="clearCommentQueue()">清空待处理</button>
      </div>
      <div class="queue-preview">
        <h3>待处理弹幕</h3>
        <div id="commentQueuePreview" class="comment-list"></div>
      </div>
      <div id="intentPreview" class="intent-preview"></div>
      <div id="commentsList" class="comment-list"></div>
    </div>
  </section>

  <section id="speech" class="view" aria-labelledby="speech-title">
    <h2 id="speech-title">播报</h2>
    <div class="split">
      <div class="panel">
        <form class="stack" onsubmit="speak(event)">
          <label for="speakText">人工播报文本</label>
          <textarea id="speakText" rows="5" placeholder="输入要让数字人说的话"></textarea>
          <button type="submit">播报</button>
        </form>
      </div>
      <div class="panel">
        <h3>直播脚本生成</h3>
        <p class="hint">根据当前商品生成并缓存一组口播段落，重复点击会优先读取缓存。</p>
        <button type="button" onclick="generateScriptForCurrentDeal()">生成当前商品脚本</button>
        <div id="scriptPreview" class="script-preview"></div>
        <h3>直播任务编排</h3>
        <div class="detail-grid">
          <div><span>状态</span><strong id="liveTaskState">-</strong></div>
          <div><span>商品</span><strong id="liveTaskDeal">-</strong></div>
          <div><span>剩余段落</span><strong id="liveTaskQueue">-</strong></div>
          <div><span>上一段</span><strong id="liveTaskLast">-</strong></div>
        </div>
        <p id="liveTaskNext" class="hint">暂无下一段</p>
        <div class="toolbar">
          <button type="button" onclick="startLiveTask()">启动任务</button>
          <button type="button" onclick="tickLiveTask()">播下一段</button>
          <button type="button" onclick="stopLiveTask()">停止任务</button>
        </div>
      </div>
    </div>
  </section>

  <section id="avatar" class="view" aria-labelledby="avatar-title">
    <h2 id="avatar-title">数字人</h2>
    <div class="split">
      <div class="panel">
        <h3>画面源</h3>
        <form class="stack" onsubmit="setAvatarSource(event)">
          <div class="detail-grid">
            <div><span>任务 ID</span><strong id="avatarJobId">-</strong></div>
            <div><span>状态</span><strong id="avatarJobState">-</strong></div>
            <div><span>状态地址</span><strong id="avatarJobStatusUrl">-</strong></div>
            <div><span>输出视频</span><strong id="avatarJobOutput">-</strong></div>
            <div><span>播报尝试</span><strong id="avatarSpeakAttempts">-</strong></div>
            <div><span>重试次数</span><strong id="avatarSpeakRetries">-</strong></div>
          </div>
          <button type="button" onclick="refreshAvatarJobStatus()">刷新数字人任务</button>
          <label for="avatarSourceUrl">数字人服务 URL</label>
          <input id="avatarSourceUrl" placeholder="例如 http://127.0.0.1:9000/avatar" />
          <button type="submit">接入数字人画面</button>
        </form>
        <p class="hint">如果你的数字人模型输出一个本地网页、MJPEG、WebRTC 页面或播放器页面，把地址填在这里。未设置时显示占位待机画面。</p>
      </div>
      <div class="panel stage-panel">
        <h3>预览</h3>
        <iframe title="数字人画面预览" src="/obs/avatar"></iframe>
      </div>
    </div>
  </section>

  <section id="obs" class="view" aria-labelledby="obs-title">
    <h2 id="obs-title">OBS</h2>
    <div class="panel">
      <h3>RTMP 推流配置预览</h3>
      <form class="stack" onsubmit="previewRtmpPlan(event)">
        <label for="rtmpBaseUrl">RTMP 地址</label>
        <input id="rtmpBaseUrl" placeholder="rtmp://你的推流地址/live" />
        <label for="rtmpStreamKey">串流密钥</label>
        <input id="rtmpStreamKey" placeholder="不会在预览中明文回显" />
        <label for="rtmpCaptureMode">采集模式</label>
        <select id="rtmpCaptureMode">
          <option value="gdigrab">Windows 窗口</option>
          <option value="dshow">DirectShow 设备</option>
          <option value="file">本地视频兜底</option>
        </select>
        <label for="rtmpCaptureTarget">采集目标</label>
        <input id="rtmpCaptureTarget" value="AI Live Program" />
        <label for="rtmpAudioSource">音频设备</label>
        <input id="rtmpAudioSource" placeholder="例如 Microphone Array" />
        <button type="submit">生成推流命令预览</button>
      </form>
      <pre id="rtmpPlanPreview" class="command-preview">尚未生成推流计划</pre>
    </div>
    <div class="panel">
      <h3>整合输出源</h3>
      <code>http://127.0.0.1:8765/obs/program</code>
      <iframe title="OBS整合输出预览" src="/obs/program"></iframe>
    </div>
    <div class="split">
      <div class="panel">
        <h3>数字人源</h3>
        <code>http://127.0.0.1:8765/obs/avatar</code>
        <iframe title="OBS数字人预览" src="/obs/avatar"></iframe>
      </div>
      <div class="panel">
        <h3>商品卡片源</h3>
        <code>http://127.0.0.1:8765/obs/card</code>
        <iframe title="OBS商品卡片预览" src="/obs/card"></iframe>
      </div>
      <div class="panel">
        <h3>状态源</h3>
        <code>http://127.0.0.1:8765/obs/status</code>
        <iframe title="OBS状态预览" src="/obs/status"></iframe>
      </div>
    </div>
  </section>

  <section id="fallback" class="view" aria-labelledby="fallback-title">
    <h2 id="fallback-title">兜底</h2>
    <div class="panel">
      <p id="fallbackState" class="talk-text">-</p>
      <div class="toolbar">
        <button type="button" onclick="fallback(true)">开启兜底</button>
        <button type="button" onclick="fallback(false)">关闭兜底</button>
      </div>
    </div>
  </section>

  <section id="logs" class="view" aria-labelledby="logs-title">
    <h2 id="logs-title">日志</h2>
    <div class="panel">
      <p id="persistedLogLine" class="muted">-</p>
      <div id="eventList" class="event-list"></div>
    </div>
  </section>

  <section id="guide" class="view" aria-labelledby="guide-title">
    <h2 id="guide-title">使用教程</h2>
    <div class="split">
      <div class="panel">
        <h3>本机演示流程</h3>
        <ol class="steps">
          <li><strong>初始化数据库</strong><code>py scripts\\init_database.py</code></li>
          <li><strong>启动 24x7 守护</strong><code>py scripts\\run_247.py --env .env</code></li>
          <li><strong>OBS 浏览器源</strong><code>http://127.0.0.1:8765/obs/program</code></li>
          <li><strong>控制台</strong><code>http://127.0.0.1:8765/console</code></li>
        </ol>
      </div>
      <div class="panel">
        <h3>抖音推流接入</h3>
        <ol class="steps">
          <li><strong>直播伴侣</strong><span>先在抖音直播伴侣创建直播，获取 RTMP 地址和串流密钥。</span></li>
          <li><strong>写入配置</strong><span>在 .env 中配置 RTMP_BASE_URL、RTMP_STREAM_KEY、RTMP_CAPTURE_MODE。</span></li>
          <li><strong>画面采集</strong><span>推荐 OBS 合成画面后，用 OBS 虚拟摄像头或窗口采集给 FFmpeg。</span></li>
          <li><strong>试播验收</strong><span>先小号或内部测试，确认音画同步、规则合规、人工接管可用。</span></li>
        </ol>
      </div>
    </div>
    <div class="panel">
      <h3>商业级注意事项</h3>
      <div class="detail-grid">
        <div><span>数字人授权</span><strong>只能使用已授权真人形象、声音和素材。</strong></div>
        <div><span>券面规则</span><strong>价格、有效期、退款、预约必须以商品页为准。</strong></div>
        <div><span>无人值守</span><strong>必须保留兜底画面、健康检查和人工接管流程。</strong></div>
        <div><span>当前状态</span><strong>本地链路可演示；真实抖音实播和真实数字人仍需现场联调。</strong></div>
      </div>
    </div>
  </section>

  <section id="system" class="view" aria-labelledby="system-title">
    <h2 id="system-title">系统</h2>
    <div class="split">
      <div class="panel">
        <h3>运行命令</h3>
        <code>py scripts\\init_database.py --db output\\live.db --csv data\\deals.csv</code>
        <code>py scripts\\run_247.py --env .env --print-plan</code>
        <code>py scripts\\run_247.py --env .env</code>
      </div>
      <div class="panel">
        <h3>自检命令</h3>
        <code>py scripts\\self_check_database.py</code>
        <code>py scripts\\self_check_realtime.py</code>
        <code>py scripts\\self_check_247.py</code>
        <code>py scripts\\self_check_llm.py</code>
      </div>
    </div>
    <div class="panel">
      <h3>当前工程边界</h3>
      <p class="talk-text">工作台、商品库、OBS 输出、Mock 数字人、MuseTalk 桥接和 RTMP 命令编排已在本地项目内打通。真实抖音直播需要直播伴侣账号、推流地址、OBS/FFmpeg 采集设备和真实数字人模型或 SaaS 服务完成联调。</p>
    </div>
  </section>
</main>
<script>
const POLL_MS = 2000;
let refreshTimer = null;
let latestStatus = null;
let dealEditorDirty = false;
const urlToken = new URLSearchParams(location.search).get('token');
if (urlToken) localStorage.setItem('adminToken', urlToken);
function authHeaders(extra = {}) {
  const token = localStorage.getItem('adminToken') || '';
  return token ? {...extra, 'X-Admin-Token': token} : extra;
}
async function post(url, data = {}) {
  const res = await fetch(url, {method: 'POST', headers: authHeaders({'Content-Type': 'application/json'}), body: JSON.stringify(data)});
  if (!res.ok) alert((await res.json()).error || '请求失败');
  await refreshStatus();
}
async function refreshDeals() {
  const deals = await fetch('/api/deals', {headers: authHeaders()}).then(r => r.json());
  const select = document.querySelector('#dealSelect');
  select.innerHTML = deals.deals.map(d => `<option value="${esc(d.deal_id)}">${esc(d.deal_id)} ${esc(d.merchant_name)} ${esc(d.title)}</option>`).join('');
}
async function refreshStatus() {
  const status = await fetch('/api/status', {headers: authHeaders()}).then(r => r.json());
  latestStatus = status;
  const deal = status.active_deal;
  document.querySelector('#activeLine').textContent = `${deal.merchant_name} / ${deal.title}`;
  document.querySelector('#statusPills').innerHTML = [
    ['说话', status.speaking_state],
    ['数字人', status.avatar_state],
    ['兜底', status.fallback_state],
    ['弹幕', status.comment_connection_state],
  ].map(([label, value]) => `<span class="pill"><b>${esc(label)}</b>${esc(value)}</span>`).join('');
  document.querySelector('#metricDeal').textContent = deal.deal_id;
  document.querySelector('#metricSpeaking').textContent = status.speaking_state;
  document.querySelector('#metricAvatar').textContent = status.avatar_state;
  document.querySelector('#metricComment').textContent = status.comment_connection_state;
  document.querySelector('#metricAudio').textContent = status.last_audio_provider || '-';
  document.querySelector('#currentText').textContent = status.current_text;
  document.querySelector('#audioLine').textContent = status.last_audio_path
    ? `${status.last_audio_provider} / ${status.last_audio_duration_ms}ms / ${status.last_audio_path}`
    : '语音未生成';
  document.querySelector('#fallbackState').textContent = status.fallback_state === 'active' ? '兜底画面已开启' : '兜底画面未开启';
  const avatarInput = document.querySelector('#avatarSourceUrl');
  if (document.activeElement !== avatarInput) avatarInput.value = status.avatar_source_url || '';
  document.querySelector('#avatarJobId').textContent = status.avatar_job_id || '-';
  document.querySelector('#avatarJobState').textContent = status.avatar_job_state || '-';
  document.querySelector('#avatarJobStatusUrl').textContent = status.avatar_job_status_url || '-';
  document.querySelector('#avatarJobOutput').textContent = status.avatar_job_output_video || '-';
  document.querySelector('#avatarSpeakAttempts').textContent = `${status.avatar_speak_attempt_count ?? 0}/${status.avatar_speak_max_attempts ?? 0}`;
  document.querySelector('#avatarSpeakRetries').textContent = status.avatar_speak_retry_count ?? 0;
  const danmakuLiveInput = document.querySelector('#danmakuLiveId');
  if (danmakuLiveInput && document.activeElement !== danmakuLiveInput) danmakuLiveInput.value = status.danmaku_live_id || '';
  document.querySelector('#commentQueueSize').textContent = status.comment_queue_size ?? 0;
  document.querySelector('#commentQueuePaused').textContent = status.comment_queue_paused ? 'paused' : 'active';
  document.querySelector('#commentQueueWorker').textContent = status.comment_queue_worker_active ? 'running' : 'idle';
  document.querySelector('#commentQueueReceived').textContent = status.comment_queue_received_count ?? 0;
  document.querySelector('#commentQueueProcessed').textContent = status.comment_queue_processed_count ?? 0;
  document.querySelector('#commentQueueDropped').textContent = status.comment_queue_dropped_count ?? 0;
  document.querySelector('#commentQueueCooldown').textContent = `${status.comment_reply_cooldown_seconds ?? 0}s`;
  document.querySelector('#commentQueuePreview').innerHTML = renderCommentQueue(status.comment_queue_preview || []);
  document.querySelector('#liveTaskState').textContent = status.live_task_state || '-';
  document.querySelector('#liveTaskDeal').textContent = status.live_task_deal_id || '-';
  document.querySelector('#liveTaskQueue').textContent = status.live_task_queue_size ?? 0;
  document.querySelector('#liveTaskLast').textContent = status.live_task_last_segment_id || '-';
  document.querySelector('#liveTaskNext').textContent = status.live_task_next_segment
    ? status.live_task_next_segment.text
    : '暂无下一段';
  document.querySelector('#dealDetail').innerHTML = `
    <div><span>商家</span><strong>${esc(deal.merchant_name)}</strong></div>
    <div><span>分类</span><strong>${esc(deal.category || '-')}</strong></div>
    <div><span>套餐</span><strong>${esc(deal.title)}</strong></div>
    <div><span>价格</span><strong>¥${esc(deal.price)} / 原价 ¥${esc(deal.original_price)}</strong></div>
    <div><span>优惠</span><strong>${esc(deal.discount_info || '-')}</strong></div>
    <div><span>适用人群</span><strong>${esc(deal.target_people || '-')}</strong></div>
    <div><span>直播优先级</span><strong>${esc(deal.live_priority ?? '-')} / ${deal.enabled ? '启用' : '停用'}</strong></div>
    <div><span>内容</span><strong>${esc(deal.package_items)}</strong></div>
    <div><span>简介</span><strong>${esc(deal.description || '-')}</strong></div>
    <div><span>地址</span><strong>${esc(deal.address)}</strong></div>
    <div><span>规则</span><strong>${esc(deal.valid_time)}，${esc(deal.reservation_required)}，${esc(deal.refund_policy)}</strong></div>
  `;
  const commentsHtml = status.recent_comments.slice().reverse().map(c => `<p><b>${esc(c.author)}</b><span>${esc(c.text)}</span></p>`).join('') || '<p class="muted">暂无弹幕</p>';
  document.querySelector('#commentsList').innerHTML = commentsHtml;
  document.querySelector('#overviewComments').innerHTML = commentsHtml;
  const eventsHtml = (status.recent_events || []).slice().reverse().map(e => `
    <p class="${esc(e.level || 'info')}">
      <b>${esc(e.event_type)}</b>
      <span>${esc(e.message)}</span>
      <small>${new Date((e.created_at || 0) * 1000).toLocaleString()}</small>
    </p>
  `).join('') || '<p class="muted">暂无日志</p>';
  document.querySelector('#persistedLogLine').textContent = status.event_log_path ? `持久化日志：${status.event_log_path}` : '未配置持久化日志';
  document.querySelector('#eventList').innerHTML = eventsHtml;
  const select = document.querySelector('#dealSelect');
  select.value = status.active_deal_id;
  if (!dealEditorDirty) fillDealEditor(deal);
}
function renderCommentQueue(items) {
  if (!items.length) return '<p class="muted">暂无待处理弹幕</p>';
  return items.map(item => `
    <p>
      <b>#${esc(item.queue_id)} ${esc(item.action)}</b>
      <span>${esc(item.author)}：${esc(item.text)}</span>
      <small>priority ${esc(item.priority)}</small>
    </p>
  `).join('');
}
async function pollStatus() {
  clearTimeout(refreshTimer);
  try {
    await refreshStatus();
  } finally {
    refreshTimer = setTimeout(pollStatus, POLL_MS);
  }
}
function switchDeal(e) { e.preventDefault(); post('/api/deals/switch', {deal_id: document.querySelector('#dealSelect').value}); }
function fillDealEditorFromActive() {
  if (latestStatus && latestStatus.active_deal) fillDealEditor(latestStatus.active_deal);
}
function fillDealEditor(deal) {
  const pairs = {
    dealEditorDealId: deal.deal_id,
    dealEditorMerchant: deal.merchant_name,
    dealEditorTitle: deal.title,
    dealEditorCategory: deal.category || '美食团购券',
    dealEditorPrice: deal.price,
    dealEditorOriginalPrice: deal.original_price,
    dealEditorPriority: deal.live_priority ?? 0,
    dealEditorPackage: deal.package_items,
    dealEditorDescription: deal.description,
    dealEditorHighlights: deal.highlights,
    dealEditorDiscount: deal.discount_info,
    dealEditorTargetPeople: deal.target_people,
    dealEditorAddress: deal.address,
    dealEditorBusinessArea: deal.business_area,
    dealEditorValidTime: deal.valid_time,
    dealEditorReservation: deal.reservation_required,
    dealEditorRefund: deal.refund_policy,
    dealEditorForbidden: deal.forbidden_terms || ''
  };
  for (const [id, value] of Object.entries(pairs)) {
    const element = document.querySelector(`#${id}`);
    if (element) element.value = value || '';
  }
  const enabled = document.querySelector('#dealEditorEnabled');
  if (enabled) enabled.value = deal.enabled === false ? 'false' : 'true';
  dealEditorDirty = false;
}
document.addEventListener('input', event => {
  if (event.target && event.target.closest && event.target.closest('#dealEditorForm')) {
    dealEditorDirty = true;
  }
});
async function saveDealFromForm(e) {
  e.preventDefault();
  const payload = {
    deal_id: document.querySelector('#dealEditorDealId').value,
    merchant_name: document.querySelector('#dealEditorMerchant').value,
    title: document.querySelector('#dealEditorTitle').value,
    category: document.querySelector('#dealEditorCategory').value,
    price: document.querySelector('#dealEditorPrice').value,
    original_price: document.querySelector('#dealEditorOriginalPrice').value,
    live_priority: Number(document.querySelector('#dealEditorPriority').value || 0),
    enabled: document.querySelector('#dealEditorEnabled').value === 'true',
    package_items: document.querySelector('#dealEditorPackage').value,
    description: document.querySelector('#dealEditorDescription').value,
    highlights: document.querySelector('#dealEditorHighlights').value,
    discount_info: document.querySelector('#dealEditorDiscount').value,
    target_people: document.querySelector('#dealEditorTargetPeople').value,
    address: document.querySelector('#dealEditorAddress').value,
    business_area: document.querySelector('#dealEditorBusinessArea').value,
    valid_time: document.querySelector('#dealEditorValidTime').value,
    reservation_required: document.querySelector('#dealEditorReservation').value,
    refund_policy: document.querySelector('#dealEditorRefund').value,
    forbidden_terms: document.querySelector('#dealEditorForbidden').value
  };
  await post('/api/deals/upsert', payload);
  dealEditorDirty = false;
  await refreshDeals();
}
async function uploadDealImage() {
  const fileInput = document.querySelector('#dealImageInput');
  const file = fileInput.files && fileInput.files[0];
  const dealId = document.querySelector('#dealEditorDealId').value.trim();
  if (!dealId) return alert('请先填写商品 ID');
  if (!file) return alert('请选择商品图片');
  const content = await readFileAsBase64(file);
  const res = await fetch('/api/deals/media', {
    method: 'POST',
    headers: authHeaders({'Content-Type': 'application/json'}),
    body: JSON.stringify({deal_id: dealId, kind: 'image', filename: file.name, content_base64: content})
  });
  const data = await res.json();
  if (!res.ok) return alert(data.error || '上传失败');
  dealEditorDirty = false;
  await refreshDeals();
  await refreshStatus();
}
async function uploadDealVideo() {
  const fileInput = document.querySelector('#dealVideoInput');
  const file = fileInput.files && fileInput.files[0];
  const dealId = document.querySelector('#dealEditorDealId').value.trim();
  if (!dealId) return alert('请先填写商品 ID');
  if (!file) return alert('请选择商品视频');
  const content = await readFileAsBase64(file);
  const res = await fetch('/api/deals/media', {
    method: 'POST',
    headers: authHeaders({'Content-Type': 'application/json'}),
    body: JSON.stringify({deal_id: dealId, kind: 'video', filename: file.name, content_base64: content})
  });
  const data = await res.json();
  if (!res.ok) return alert(data.error || '上传失败');
  dealEditorDirty = false;
  await refreshDeals();
  await refreshStatus();
}
async function importDealCsv() {
  const textarea = document.querySelector('#dealImportCsv');
  const content = textarea.value.trim();
  if (!content) return alert('CSV content is empty');
  const res = await fetch('/api/deals/import', {
    method: 'POST',
    headers: authHeaders({'Content-Type': 'application/json'}),
    body: JSON.stringify({format: 'csv', content})
  });
  const data = await res.json();
  if (!res.ok) return alert(data.error || 'CSV import failed');
  textarea.value = '';
  dealEditorDirty = false;
  await refreshDeals();
  await refreshStatus();
}
function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || '').split(',', 2).pop() || '');
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}
function speak(e) { e.preventDefault(); post('/api/speak', {text: document.querySelector('#speakText').value}); document.querySelector('#speakText').value = ''; }
function comment(e) { e.preventDefault(); post('/api/comments/mock', {author: document.querySelector('#commentAuthor').value, text: document.querySelector('#commentText').value}); document.querySelector('#commentText').value = ''; }
function startLiveTask() { post('/api/live/start', {deal_id: document.querySelector('#dealSelect').value}); }
function tickLiveTask() { post('/api/live/tick'); }
function stopLiveTask() { post('/api/live/stop'); }
async function previewRtmpPlan(e) {
  e.preventDefault();
  const payload = {
    enabled: true,
    base_url: document.querySelector('#rtmpBaseUrl').value,
    stream_key: document.querySelector('#rtmpStreamKey').value,
    capture_mode: document.querySelector('#rtmpCaptureMode').value,
    capture_target: document.querySelector('#rtmpCaptureTarget').value,
    audio_source: document.querySelector('#rtmpAudioSource').value,
    ffmpeg_path: 'ffmpeg'
  };
  const res = await fetch('/api/rtmp/plan', {method: 'POST', headers: authHeaders({'Content-Type': 'application/json'}), body: JSON.stringify(payload)});
  const data = await res.json();
  document.querySelector('#rtmpPlanPreview').textContent = [
    `OK: ${data.ok ? 'yes' : 'no'}`,
    `FFmpeg: ${data.ffmpeg?.available ? data.ffmpeg.version : (data.ffmpeg?.error || 'unavailable')}`,
    `Missing: ${(data.missing || []).join(', ') || '-'}`,
    `RTMP: ${data.rtmp_url || '-'}`,
    `OBS: ${data.obs_program_url || '/obs/program'}`,
    `Command: ${(data.command_preview || []).join(' ') || '-'}`
  ].join('\n');
}
function configureDanmaku(e) {
  e.preventDefault();
  post('/api/danmaku/config', {
    enabled: true,
    live_id: document.querySelector('#danmakuLiveId').value,
    cookie: document.querySelector('#danmakuCookie').value
  });
}
function startDanmaku() { post('/api/danmaku/start'); }
function stopDanmaku() { post('/api/danmaku/stop'); }
function pauseCommentQueue() { post('/api/comments/queue/pause'); }
function resumeCommentQueue() { post('/api/comments/queue/resume'); }
function clearCommentQueue() {
  if (confirm('清空所有待处理弹幕？')) post('/api/comments/queue/clear');
}
async function handleComment() {
  const payload = {author: document.querySelector('#commentAuthor').value, text: document.querySelector('#commentText').value};
  const res = await fetch('/api/comments/handle', {method: 'POST', headers: authHeaders({'Content-Type': 'application/json'}), body: JSON.stringify(payload)});
  const data = await res.json();
  if (!res.ok) {
    alert(data.error || '弹幕处理失败');
    return;
  }
  document.querySelector('#intentPreview').innerHTML = `
    <div><span>动作</span><strong>${esc(data.intent.action)}</strong></div>
    <div><span>目标商品</span><strong>${esc(data.intent.target_deal_id || '-')}</strong></div>
    <div><span>优先级</span><strong>${esc(data.intent.priority)}</strong></div>
  `;
  document.querySelector('#commentText').value = '';
  await refreshStatus();
}
function setAvatarSource(e) { e.preventDefault(); post('/api/avatar/source', {source_url: document.querySelector('#avatarSourceUrl').value}); }
function refreshAvatarJobStatus() { post('/api/avatar/job/status'); }
function fallback(on) { post(on ? '/api/fallback/on' : '/api/fallback/off'); }
async function generateScriptForCurrentDeal() {
  const dealId = document.querySelector('#dealSelect').value;
  const res = await fetch('/api/scripts/generate', {method: 'POST', headers: authHeaders({'Content-Type': 'application/json'}), body: JSON.stringify({deal_id: dealId})});
  const data = await res.json();
  if (!res.ok) {
    alert(data.error || '脚本生成失败');
    return;
  }
  document.querySelector('#scriptPreview').innerHTML = `
    <p class="muted">脚本 ${esc(data.script_id)} / ${esc(data.template_version)}</p>
    ${data.segments.map(segment => `<div class="script-segment"><b>${esc(segment.kind)}</b><span>${esc(segment.text)}</span></div>`).join('')}
  `;
}
function esc(value) { return String(value ?? '').replace(/[&<>"']/g, s => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[s])); }
document.querySelectorAll('.menu-item').forEach(button => {
  button.addEventListener('click', () => {
    document.querySelectorAll('.menu-item').forEach(item => item.classList.remove('active'));
    document.querySelectorAll('.view').forEach(view => view.classList.remove('active'));
    button.classList.add('active');
    document.querySelector(`#${button.dataset.target}`).classList.add('active');
  });
});
refreshDeals().finally(pollStatus);
</script>
""",
    )


def render_obs_card(status: dict[str, object]) -> str:
    deal = status["active_deal"]
    assert isinstance(deal, dict)
    image_url = _first_media_url(str(deal.get("image_paths", "")))
    video_url = _first_media_url(str(deal.get("video_paths", "")))
    media_html = ""
    if video_url:
        poster_attr = f' poster="{html.escape(image_url)}"' if image_url else ""
        media_html = (
            f'<video class="obs-card-video" src="{html.escape(video_url)}"{poster_attr} '
            'autoplay muted loop playsinline></video>'
        )
    elif image_url:
        media_html = f'<img class="obs-card-image" src="{html.escape(image_url)}" alt="{html.escape(str(deal["title"]))}" />'
    return _page(
        "OBS Card",
        f"""
<main class="obs-card">
  {media_html}
  <div class="merchant">{html.escape(str(deal["merchant_name"]))}</div>
  <div class="title">{html.escape(str(deal["title"]))}</div>
  <div><span class="price">¥{html.escape(str(deal["price"]))}</span><span class="original">¥{html.escape(str(deal["original_price"]))}</span></div>
  <div class="line">{html.escape(str(deal["package_items"]))}</div>
  <div class="line">{html.escape(str(deal["address"]))} · {html.escape(str(deal["business_area"]))}</div>
  <div class="talk">{html.escape(str(status["current_text"]))}</div>
</main>
<script>setTimeout(() => location.reload(), 1000)</script>
""",
    )


def _first_media_url(value: str) -> str:
    for part in re.split(r"[;\n]", value or ""):
        candidate = part.strip()
        if candidate.startswith("/media/") or candidate.startswith("http://") or candidate.startswith("https://"):
            return candidate
    return ""


def render_obs_avatar(status: dict[str, object]) -> str:
    return _page(
        "OBS Avatar",
        f"""
<main class="avatar-page">
  {_render_avatar_stage(status)}
</main>
<script>setTimeout(() => location.reload(), 1000)</script>
""",
    )


def render_obs_program(status: dict[str, object]) -> str:
    deal = status["active_deal"]
    assert isinstance(deal, dict)
    return _page(
        "OBS Program",
        f"""
<main class="program">
  <section class="program-avatar">
    {_render_avatar_stage(status)}
  </section>
  <section class="program-info">
    <div class="merchant">{html.escape(str(deal["merchant_name"]))}</div>
    <div class="title">{html.escape(str(deal["title"]))}</div>
    <div><span class="price">¥{html.escape(str(deal["price"]))}</span><span class="original">¥{html.escape(str(deal["original_price"]))}</span></div>
    <div class="line">{html.escape(str(deal["package_items"]))}</div>
    <div class="line">{html.escape(str(deal["address"]))} · {html.escape(str(deal["business_area"]))}</div>
    <div class="talk">{html.escape(str(status["current_text"]))}</div>
    <div class="program-status">数字人：{html.escape(str(status["avatar_state"]))}　兜底：{html.escape(str(status["fallback_state"]))}</div>
  </section>
</main>
<script>setTimeout(() => location.reload(), 1000)</script>
""",
    )


def render_obs_status(status: dict[str, object]) -> str:
    rows = {
        "active_deal_id": status["active_deal_id"],
        "speaking_state": status["speaking_state"],
        "avatar_state": status["avatar_state"],
        "avatar_command_state": status["avatar_command_state"],
        "avatar_command_endpoint": status["avatar_command_endpoint"] or "-",
        "avatar_speak_attempt_count": status["avatar_speak_attempt_count"],
        "avatar_speak_retry_count": status["avatar_speak_retry_count"],
        "fallback_state": status["fallback_state"],
        "comment_connection_state": status["comment_connection_state"],
        "latest_error": status["latest_error"] or "-",
    }
    body = "".join(f"<tr><th>{html.escape(key)}</th><td>{html.escape(str(value))}</td></tr>" for key, value in rows.items())
    return _page("OBS Status", f"<main><h1>OBS Status</h1><table>{body}</table><script>setTimeout(() => location.reload(), 1000)</script></main>")


def _render_avatar_stage(status: dict[str, object]) -> str:
    source_url = str(status.get("avatar_source_url") or "")
    if source_url:
        return f"""<div class="avatar-stage connected">
  <iframe title="数字人服务画面" src="{html.escape(source_url, quote=True)}" allow="autoplay; camera; microphone"></iframe>
</div>"""
    state = html.escape(str(status.get("avatar_state") or "placeholder-ready"))
    text = html.escape(str(status.get("current_text") or "实时数字人待机中。"))
    return f"""<div class="avatar-stage placeholder">
  <div class="avatar-silhouette">
    <div class="avatar-head"></div>
    <div class="avatar-body"></div>
  </div>
  <div class="avatar-caption">
    <strong>数字人画面待接入</strong>
    <span>{state}</span>
    <p>{text}</p>
  </div>
</div>"""


def _page(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
  <style>
    body {{ margin: 0; font-family: Arial, "Microsoft YaHei", sans-serif; background: #10131a; color: #f6f7fb; }}
    main {{ padding: 24px; }}
    h1 {{ margin: 0; font-size: 26px; }}
    h2 {{ margin: 0 0 16px; font-size: 22px; }}
    h3 {{ margin: 0 0 12px; font-size: 16px; }}
    label {{ font-size: 13px; color: #aeb7c2; }}
    input, select, textarea, button {{ box-sizing: border-box; min-height: 38px; padding: 0 10px; font-size: 14px; border-radius: 6px; border: 1px solid rgba(255,255,255,0.18); }}
    input, select, textarea {{ color: #f6f7fb; background: #171c25; }}
    textarea {{ width: 100%; padding: 10px; resize: vertical; }}
    button {{ cursor: pointer; color: #10131a; background: #f1c84b; border-color: #f1c84b; font-weight: 700; }}
    code {{ display: block; padding: 10px; margin-bottom: 12px; color: #f7d86b; background: #171c25; border: 1px solid rgba(255,255,255,0.12); border-radius: 6px; overflow-wrap: anywhere; }}
    iframe {{ width: 100%; height: 280px; border: 1px solid rgba(255,255,255,0.14); background: #10131a; }}
    .app-shell {{ display: grid; grid-template-columns: 180px minmax(0, 1fr); grid-template-rows: auto 1fr; gap: 20px; min-height: 100vh; }}
    .topbar {{ grid-column: 1 / -1; display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; padding-bottom: 16px; border-bottom: 1px solid rgba(255,255,255,0.12); }}
    .menu {{ display: flex; flex-direction: column; gap: 8px; }}
    .menu-item {{ width: 100%; color: #f6f7fb; background: transparent; border-color: rgba(255,255,255,0.14); text-align: left; }}
    .menu-item.active {{ color: #10131a; background: #f1c84b; border-color: #f1c84b; }}
    .view {{ display: none; min-width: 0; }}
    .view.active {{ display: block; }}
    .muted {{ color: #aeb7c2; }}
    .pills {{ display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; }}
    .pill {{ display: inline-flex; gap: 6px; align-items: center; padding: 7px 10px; background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.14); border-radius: 999px; color: #dfe7ef; font-size: 13px; }}
    .metrics {{ display: grid; grid-template-columns: repeat(4, minmax(130px, 1fr)); gap: 12px; margin-bottom: 16px; }}
    .metric, .panel {{ padding: 16px; background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.14); border-radius: 8px; }}
    .metric span, .detail-grid span {{ display: block; color: #aeb7c2; font-size: 13px; margin-bottom: 6px; }}
    .metric strong {{ font-size: 20px; }}
    .split {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }}
    .stage-layout {{ display: grid; grid-template-columns: minmax(420px, 1.3fr) minmax(320px, 0.7fr); gap: 16px; }}
    .stage-panel iframe {{ height: 420px; }}
    .side-panel {{ display: grid; gap: 16px; align-content: start; }}
    .toolbar {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
    .stack {{ display: grid; gap: 10px; }}
    .talk-text {{ margin: 0; color: #dfe7ef; font-size: 18px; line-height: 1.6; }}
    .comment-list {{ display: grid; gap: 8px; max-height: 420px; overflow: auto; }}
    .comment-list p {{ margin: 0; padding: 10px 12px; background: rgba(0,0,0,0.18); border-radius: 6px; }}
    .comment-list b {{ display: inline-block; margin-right: 8px; color: #f7d86b; }}
    .comment-list small {{ display: block; margin-top: 4px; color: #94a3b8; }}
    .queue-preview {{ margin-top: 14px; }}
    .event-list {{ display: grid; gap: 8px; max-height: 560px; overflow: auto; }}
    .event-list p {{ margin: 0; padding: 10px 12px; background: rgba(0,0,0,0.18); border-left: 3px solid #6ee7b7; border-radius: 6px; }}
    .event-list p.error {{ border-left-color: #fb7185; }}
    .event-list b {{ display: inline-block; min-width: 150px; color: #f7d86b; }}
    .event-list span {{ color: #dfe7ef; }}
    .event-list small {{ display: block; margin-top: 4px; color: #93a4b7; }}
    .intent-preview {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 12px 0; }}
    .intent-preview div {{ padding: 10px 12px; background: rgba(0,0,0,0.18); border-radius: 6px; }}
    .intent-preview span {{ display: block; margin-bottom: 6px; color: #aeb7c2; font-size: 13px; }}
    .intent-preview strong {{ color: #f7d86b; }}
    .steps {{ display: grid; gap: 12px; padding-left: 20px; margin: 0; }}
    .steps li {{ padding: 10px 12px; background: rgba(0,0,0,0.18); border-radius: 6px; }}
    .steps strong {{ display: block; margin-bottom: 6px; color: #f7d86b; }}
    .steps span {{ display: block; color: #dfe7ef; line-height: 1.45; }}
    .script-preview {{ display: grid; gap: 10px; margin-top: 12px; max-height: 320px; overflow: auto; }}
    .script-segment {{ padding: 10px 12px; background: rgba(0,0,0,0.18); border-radius: 6px; }}
    .script-segment b {{ display: block; margin-bottom: 6px; color: #f7d86b; }}
    .script-segment span {{ color: #dfe7ef; line-height: 1.45; }}
    .command-preview {{ white-space: pre-wrap; word-break: break-word; padding: 12px; background: rgba(0,0,0,0.24); border-radius: 6px; color: #dfe7ef; }}
    .detail-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 16px; }}
    .detail-grid div {{ padding: 12px; background: rgba(0,0,0,0.18); border-radius: 6px; }}
    .obs-card {{ box-sizing: border-box; width: 520px; min-height: 360px; background: rgba(8,12,18,0.88); border: 2px solid rgba(255,255,255,0.22); }}
    .obs-card-image {{ width: 100%; height: 132px; object-fit: cover; border-radius: 6px; margin-bottom: 12px; background: rgba(255,255,255,0.08); }}
    .obs-card-video {{ width: 100%; height: 132px; object-fit: cover; border-radius: 6px; margin-bottom: 12px; background: rgba(255,255,255,0.08); }}
    .avatar-page {{ width: 720px; height: 720px; padding: 0; background: #05070a; }}
    .avatar-stage {{ position: relative; box-sizing: border-box; width: 100%; height: 100%; min-height: 420px; overflow: hidden; background: #05070a; border: 1px solid rgba(255,255,255,0.12); border-radius: 8px; }}
    .avatar-stage iframe {{ width: 100%; height: 100%; border: 0; }}
    .avatar-stage.placeholder {{ display: grid; place-items: center; }}
    .avatar-silhouette {{ position: relative; width: 180px; height: 260px; opacity: 0.85; }}
    .avatar-head {{ position: absolute; left: 45px; top: 0; width: 90px; height: 112px; border-radius: 44px 44px 38px 38px; background: #d6c0a1; }}
    .avatar-body {{ position: absolute; left: 10px; top: 118px; width: 160px; height: 130px; border-radius: 52px 52px 16px 16px; background: #334155; }}
    .avatar-caption {{ position: absolute; left: 20px; right: 20px; bottom: 20px; padding: 14px; background: rgba(0,0,0,0.5); border: 1px solid rgba(255,255,255,0.14); border-radius: 8px; }}
    .avatar-caption strong, .avatar-caption span {{ display: block; }}
    .avatar-caption span {{ color: #f7d86b; margin-top: 4px; }}
    .avatar-caption p {{ margin: 8px 0 0; color: #dfe7ef; line-height: 1.45; }}
    .program {{ box-sizing: border-box; display: grid; grid-template-columns: minmax(0, 1fr) 420px; gap: 20px; width: 1280px; height: 720px; padding: 24px; background: #05070a; }}
    .program-avatar .avatar-stage {{ height: 672px; min-height: 0; }}
    .program-info {{ box-sizing: border-box; padding: 24px; background: rgba(8,12,18,0.9); border: 2px solid rgba(255,255,255,0.18); }}
    .program-status {{ margin-top: 18px; color: #aeb7c2; font-size: 16px; }}
    .merchant {{ font-size: 22px; color: #ffd66b; margin-bottom: 10px; }}
    .title {{ font-size: 34px; font-weight: 700; margin-bottom: 16px; }}
    .price {{ font-size: 54px; font-weight: 800; color: #ff5a3c; }}
    .original {{ font-size: 22px; color: #aeb7c2; text-decoration: line-through; margin-left: 12px; }}
    .line {{ font-size: 20px; line-height: 1.45; margin-top: 16px; }}
    .talk {{ margin-top: 20px; padding-top: 18px; border-top: 1px solid rgba(255,255,255,0.18); color: #dfe7ef; font-size: 20px; line-height: 1.45; }}
    th, td {{ text-align: left; padding: 8px 12px; border-bottom: 1px solid rgba(255,255,255,0.14); }}
    @media (max-width: 860px) {{
      .app-shell {{ grid-template-columns: 1fr; }}
      .topbar, .split, .stage-layout {{ display: block; }}
      .menu {{ flex-direction: row; overflow-x: auto; padding-bottom: 4px; }}
      .menu-item {{ width: auto; white-space: nowrap; }}
      .metrics, .detail-grid {{ grid-template-columns: 1fr; }}
      .panel {{ margin-bottom: 12px; }}
    }}
  </style>
</head>
<body>{body}</body>
</html>"""
