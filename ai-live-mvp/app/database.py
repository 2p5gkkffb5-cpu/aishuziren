from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Iterable

from app.models import Deal, GeneratedScript, ScriptSegment


DEAL_FIELDS = list(Deal.__dataclass_fields__.keys())
DEAL_COLUMN_TYPES = {
    "live_priority": "INTEGER NOT NULL DEFAULT 0",
    "enabled": "INTEGER NOT NULL DEFAULT 1",
}


class LiveDatabase:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.db_path)
        self.connection.row_factory = sqlite3.Row

    def initialize(self) -> None:
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS deals (
                deal_id TEXT PRIMARY KEY,
                merchant_name TEXT NOT NULL,
                title TEXT NOT NULL,
                price TEXT NOT NULL,
                original_price TEXT NOT NULL,
                package_items TEXT NOT NULL,
                address TEXT NOT NULL,
                business_area TEXT NOT NULL,
                valid_time TEXT NOT NULL,
                reservation_required TEXT NOT NULL,
                holiday_policy TEXT NOT NULL,
                refund_policy TEXT NOT NULL,
                parking TEXT NOT NULL,
                phone TEXT NOT NULL,
                highlights TEXT NOT NULL,
                forbidden_terms TEXT NOT NULL,
                faq_json TEXT NOT NULL,
                image_paths TEXT NOT NULL,
                video_paths TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                discount_info TEXT NOT NULL DEFAULT '',
                target_people TEXT NOT NULL DEFAULT '',
                live_priority INTEGER NOT NULL DEFAULT 0,
                enabled INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        self._migrate_deals_table()
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS live_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS generated_scripts (
                script_id TEXT PRIMARY KEY,
                deal_id TEXT NOT NULL,
                template_version TEXT NOT NULL,
                segments_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_generated_scripts_deal
            ON generated_scripts(deal_id, template_version, created_at)
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS live_task_state (
                state_key TEXT PRIMARY KEY,
                state TEXT NOT NULL,
                deal_id TEXT NOT NULL,
                queue_json TEXT NOT NULL,
                last_segment_id TEXT NOT NULL,
                started_at REAL NOT NULL DEFAULT 0,
                loop_count INTEGER NOT NULL DEFAULT 0,
                next_tick_at REAL NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL DEFAULT 0
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS comment_queue (
                queue_id INTEGER PRIMARY KEY,
                author TEXT NOT NULL,
                text TEXT NOT NULL,
                action TEXT NOT NULL,
                target_deal_id TEXT NOT NULL,
                priority INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at REAL NOT NULL DEFAULT 0,
                processed_at REAL NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL DEFAULT 0
            )
            """
        )
        self.connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_comment_queue_pending
            ON comment_queue(status, priority DESC, queue_id ASC)
            """
        )
        self.connection.commit()

    def upsert_deals(self, deals: Iterable[Deal]) -> None:
        placeholders = ", ".join("?" for _ in DEAL_FIELDS)
        columns = ", ".join(DEAL_FIELDS)
        updates = ", ".join(f"{field}=excluded.{field}" for field in DEAL_FIELDS if field != "deal_id")
        sql = f"INSERT INTO deals ({columns}) VALUES ({placeholders}) ON CONFLICT(deal_id) DO UPDATE SET {updates}"
        rows = [tuple(self._db_value(getattr(deal, field)) for field in DEAL_FIELDS) for deal in deals]
        self.connection.executemany(sql, rows)
        self.connection.commit()

    def list_deals(self) -> dict[str, Deal]:
        rows = self.connection.execute("SELECT * FROM deals ORDER BY deal_id").fetchall()
        return {row["deal_id"]: self._deal_from_row(row) for row in rows}

    def get_deal(self, deal_id: str) -> Deal | None:
        row = self.connection.execute("SELECT * FROM deals WHERE deal_id = ?", (deal_id,)).fetchone()
        return self._deal_from_row(row) if row else None

    def set_setting(self, key: str, value: str) -> None:
        self.connection.execute(
            """
            INSERT INTO live_settings (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP
            """,
            (key, value),
        )
        self.connection.commit()

    def get_setting(self, key: str, default: str = "") -> str:
        row = self.connection.execute("SELECT value FROM live_settings WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default

    def save_generated_script(
        self,
        deal_id: str,
        template_version: str,
        segments: list[ScriptSegment],
    ) -> GeneratedScript:
        script = GeneratedScript(
            script_id=uuid.uuid4().hex,
            deal_id=deal_id,
            template_version=template_version,
            segments=segments,
        )
        self.connection.execute(
            """
            INSERT INTO generated_scripts (script_id, deal_id, template_version, segments_json)
            VALUES (?, ?, ?, ?)
            """,
            (
                script.script_id,
                script.deal_id,
                script.template_version,
                json.dumps([segment.to_dict() for segment in segments], ensure_ascii=False),
            ),
        )
        self.connection.commit()
        return script

    def get_latest_generated_script(self, deal_id: str, template_version: str) -> GeneratedScript | None:
        row = self.connection.execute(
            """
            SELECT * FROM generated_scripts
            WHERE deal_id = ? AND template_version = ?
            ORDER BY created_at DESC, script_id DESC
            LIMIT 1
            """,
            (deal_id, template_version),
        ).fetchone()
        return self._script_from_row(row) if row else None

    def list_generated_scripts(self, deal_id: str) -> list[GeneratedScript]:
        rows = self.connection.execute(
            """
            SELECT * FROM generated_scripts
            WHERE deal_id = ?
            ORDER BY created_at DESC, script_id DESC
            """,
            (deal_id,),
        ).fetchall()
        return [self._script_from_row(row) for row in rows]

    def save_live_task_state(
        self,
        state: str,
        deal_id: str,
        queue: list[ScriptSegment],
        last_segment_id: str,
        started_at: float,
        loop_count: int,
        next_tick_at: float,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO live_task_state (
                state_key, state, deal_id, queue_json, last_segment_id,
                started_at, loop_count, next_tick_at, updated_at
            )
            VALUES ('default', ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(state_key) DO UPDATE SET
                state=excluded.state,
                deal_id=excluded.deal_id,
                queue_json=excluded.queue_json,
                last_segment_id=excluded.last_segment_id,
                started_at=excluded.started_at,
                loop_count=excluded.loop_count,
                next_tick_at=excluded.next_tick_at,
                updated_at=excluded.updated_at
            """,
            (
                state,
                deal_id,
                json.dumps([segment.to_dict() for segment in queue], ensure_ascii=False),
                last_segment_id,
                float(started_at),
                int(loop_count),
                float(next_tick_at),
                time.time(),
            ),
        )
        self.connection.commit()

    def get_live_task_state(self) -> dict[str, object] | None:
        row = self.connection.execute(
            """
            SELECT * FROM live_task_state
            WHERE state_key = 'default'
            """
        ).fetchone()
        if row is None:
            return None
        raw_queue = json.loads(str(row["queue_json"] or "[]"))
        queue = [ScriptSegment.from_dict(item) for item in raw_queue if isinstance(item, dict)]
        return {
            "state": str(row["state"]),
            "deal_id": str(row["deal_id"]),
            "queue": queue,
            "last_segment_id": str(row["last_segment_id"]),
            "started_at": float(row["started_at"] or 0),
            "loop_count": int(row["loop_count"] or 0),
            "next_tick_at": float(row["next_tick_at"] or 0),
            "updated_at": float(row["updated_at"] or 0),
        }

    def enqueue_comment(
        self,
        queue_id: int,
        author: str,
        text: str,
        action: str,
        target_deal_id: str,
        priority: int,
        created_at: float,
    ) -> None:
        now = time.time()
        self.connection.execute(
            """
            INSERT INTO comment_queue (
                queue_id, author, text, action, target_deal_id,
                priority, status, created_at, processed_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, 0, ?)
            ON CONFLICT(queue_id) DO UPDATE SET
                author=excluded.author,
                text=excluded.text,
                action=excluded.action,
                target_deal_id=excluded.target_deal_id,
                priority=excluded.priority,
                status='pending',
                created_at=excluded.created_at,
                processed_at=0,
                updated_at=excluded.updated_at
            """,
            (
                int(queue_id),
                author,
                text,
                action,
                target_deal_id,
                int(priority),
                float(created_at),
                now,
            ),
        )
        self.connection.commit()

    def list_pending_comments(self, limit: int = 200) -> list[dict[str, object]]:
        rows = self.connection.execute(
            """
            SELECT * FROM comment_queue
            WHERE status = 'pending'
            ORDER BY priority DESC, queue_id ASC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
        return [self._comment_from_row(row) for row in rows]

    def mark_comment_processed(self, queue_id: int) -> None:
        now = time.time()
        self.connection.execute(
            """
            UPDATE comment_queue
            SET status = 'processed', processed_at = ?, updated_at = ?
            WHERE queue_id = ?
            """,
            (now, now, int(queue_id)),
        )
        self.connection.commit()

    def clear_pending_comments(self) -> int:
        now = time.time()
        cursor = self.connection.execute(
            """
            UPDATE comment_queue
            SET status = 'cleared', processed_at = ?, updated_at = ?
            WHERE status = 'pending'
            """,
            (now, now),
        )
        self.connection.commit()
        return int(cursor.rowcount or 0)

    def close(self) -> None:
        self.connection.close()

    @staticmethod
    def _deal_from_row(row: sqlite3.Row) -> Deal:
        return Deal.from_row({field: row[field] for field in DEAL_FIELDS})

    @staticmethod
    def _db_value(value: object) -> object:
        if isinstance(value, bool):
            return 1 if value else 0
        return value

    def _migrate_deals_table(self) -> None:
        existing = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(deals)").fetchall()
        }
        for field in DEAL_FIELDS:
            if field in existing:
                continue
            column_type = DEAL_COLUMN_TYPES.get(field, "TEXT NOT NULL DEFAULT ''")
            self.connection.execute(f"ALTER TABLE deals ADD COLUMN {field} {column_type}")
        self.connection.commit()

    @staticmethod
    def _comment_from_row(row: sqlite3.Row) -> dict[str, object]:
        return {
            "queue_id": int(row["queue_id"]),
            "author": str(row["author"]),
            "text": str(row["text"]),
            "action": str(row["action"]),
            "target_deal_id": str(row["target_deal_id"]),
            "priority": int(row["priority"] or 0),
            "status": str(row["status"]),
            "created_at": float(row["created_at"] or 0),
            "processed_at": float(row["processed_at"] or 0),
            "updated_at": float(row["updated_at"] or 0),
        }

    @staticmethod
    def _script_from_row(row: sqlite3.Row) -> GeneratedScript:
        raw_segments = json.loads(str(row["segments_json"] or "[]"))
        segments = [ScriptSegment.from_dict(item) for item in raw_segments if isinstance(item, dict)]
        return GeneratedScript(
            script_id=str(row["script_id"]),
            deal_id=str(row["deal_id"]),
            template_version=str(row["template_version"]),
            segments=segments,
            created_at=str(row["created_at"]),
        )
