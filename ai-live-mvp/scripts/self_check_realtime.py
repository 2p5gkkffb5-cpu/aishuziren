from __future__ import annotations

import json
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.product_store import load_deals
from app.realtime import LiveRuntime, build_server, render_console
from app.database import LiveDatabase


class TestAvatarHandler(BaseHTTPRequestHandler):
    requests: list[dict[str, object]] = []
    job_statuses: list[str] = ["ready"]
    fail_next_speak_count: int = 0

    def do_GET(self) -> None:
        if self.path == "/api/health":
            self._send_json({"ok": True})
            return
        if self.path == "/api/jobs/job-1":
            status = self.job_statuses.pop(0) if len(self.job_statuses) > 1 else self.job_statuses[0]
            output_video = "output.mp4" if status == "ready" else ""
            self._send_json({"job_id": "job-1", "status": status, "output_video": output_video})
            return
        self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if self.path != "/api/speak":
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        payload = json.loads(raw)
        self.requests.append(payload)
        if self.fail_next_speak_count > 0:
            TestAvatarHandler.fail_next_speak_count -= 1
            self._send_json({"error": "temporary avatar failure"}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        host, port = self.server.server_address
        self._send_json(
            {
                "ok": True,
                "accepted": True,
                "received_text": payload.get("text"),
                "job_id": "job-1",
                "status_url": f"http://{host}:{port}/api/jobs/job-1",
                "avatar_url": f"http://{host}:{port}/avatar",
            }
        )

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send_json(self, data: dict[str, object], status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def start_test_avatar_server() -> tuple[ThreadingHTTPServer, str]:
    TestAvatarHandler.requests = []
    TestAvatarHandler.job_statuses = ["ready"]
    TestAvatarHandler.fail_next_speak_count = 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), TestAvatarHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}/avatar"


def start_threaded_server(server: ThreadingHTTPServer) -> str:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return f"http://{host}:{port}"


def get_status_code(url: str, token: str = "") -> int:
    headers = {"X-Admin-Token": token} if token else {}
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=3) as response:
            return response.status
    except HTTPError as error:
        return error.code


def get_json(url: str, token: str = "") -> dict[str, object]:
    headers = {"X-Admin-Token": token} if token else {}
    request = Request(url, headers=headers)
    with urlopen(request, timeout=3) as response:
        data = json.loads(response.read().decode("utf-8"))
        assert isinstance(data, dict)
        return data


def get_text(url: str, token: str = "") -> str:
    headers = {"X-Admin-Token": token} if token else {}
    request = Request(url, headers=headers)
    with urlopen(request, timeout=3) as response:
        return response.read().decode("utf-8")


def get_bytes(url: str, token: str = "") -> bytes:
    headers = {"X-Admin-Token": token} if token else {}
    request = Request(url, headers=headers)
    with urlopen(request, timeout=3) as response:
        return response.read()


def post_json(url: str, payload: dict[str, object], token: str = "") -> dict[str, object]:
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if token:
        headers["X-Admin-Token"] = token
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urlopen(request, timeout=3) as response:
        data = json.loads(response.read().decode("utf-8"))
        assert isinstance(data, dict)
        return data


def post_status_code(url: str, payload: dict[str, object], token: str = "") -> int:
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if token:
        headers["X-Admin-Token"] = token
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(request, timeout=3) as response:
            return response.status
    except HTTPError as error:
        return error.code


def main() -> None:
    runtime = LiveRuntime(load_deals(PROJECT_ROOT / "data" / "deals.csv"))

    assert runtime.status()["active_deal_id"] == "D001"
    assert runtime.status()["recent_events"][-1]["event_type"] == "runtime_started"
    assert runtime.status()["active_deal"]["category"] == "美食团购券"
    assert runtime.status()["active_deal"]["live_priority"] == 10
    assert runtime.status()["active_deal"]["enabled"] is True
    runtime.switch_deal("D002")
    assert runtime.status()["active_deal_id"] == "D002"
    assert runtime.status()["recent_events"][-1]["event_type"] == "deal_switched"
    assert [event["event_type"] for event in runtime.status()["recent_events"]].count("deal_switched") == 1

    before = len(runtime.status()["recent_comments"])
    try:
        runtime.add_comment("   ")
    except ValueError:
        pass
    else:
        raise AssertionError("empty comment should be rejected")
    assert len(runtime.status()["recent_comments"]) == before

    runtime.add_comment("多少钱？", "测试观众")
    assert runtime.status()["recent_comments"][-1]["text"] == "多少钱？"

    assert runtime.status()["recent_events"][-1]["event_type"] == "comment_received"

    avatar_server, avatar_url = start_test_avatar_server()
    runtime.set_avatar_source(avatar_url)
    assert runtime.status()["avatar_source_url"] == avatar_url
    assert runtime.status()["avatar_state"] == "source-ready"

    runtime.check_avatar_health()
    assert runtime.status()["avatar_command_state"] == "healthy"
    job_api_server = build_server(PROJECT_ROOT, port=0, avatar_source_url=avatar_url)
    job_api_base_url = start_threaded_server(job_api_server)
    try:
        job_api_server.RequestHandlerClass.runtime.speak("avatar job api test")
        job_api_status = post_json(f"{job_api_base_url}/api/avatar/job/status", {})
        assert job_api_status["avatar_job_state"] == "ready"
    finally:
        job_api_server.shutdown()
        job_api_server.server_close()

    runtime.speak("这是一条实时播报测试。")
    status = runtime.status()
    assert status["current_text"] == "这是一条实时播报测试。"
    assert status["speaking_state"] == "speaking"
    assert status["last_audio_path"]
    assert status["last_audio_duration_ms"] > 0
    assert status["last_audio_provider"] in {"windows-sapi", "silence-fallback"}
    assert status["avatar_state"] == "source-speaking"
    assert status["avatar_command_state"] == "sent"
    assert TestAvatarHandler.requests[-1]["text"] == "这是一条实时播报测试。"
    assert TestAvatarHandler.requests[-1]["deal_id"] == "D002"
    assert str(TestAvatarHandler.requests[-1]["audio_path"]).endswith(".wav")
    assert TestAvatarHandler.requests[-1]["audio_duration_ms"] == status["last_audio_duration_ms"]
    assert TestAvatarHandler.requests[-1]["audio_provider"] == status["last_audio_provider"]
    assert status["recent_events"][-1]["event_type"] == "avatar_speak_sent"
    assert status["avatar_job_id"] == "job-1"
    assert status["avatar_job_status_url"].endswith("/api/jobs/job-1")
    assert status["avatar_job_state"] == "accepted"
    refreshed_job = runtime.refresh_avatar_job_status()
    assert refreshed_job["avatar_job_state"] == "ready"
    assert refreshed_job["avatar_job_output_video"] == "output.mp4"

    avatar_server.shutdown()
    avatar_server.server_close()

    retry_avatar_server, retry_avatar_url = start_test_avatar_server()
    try:
        TestAvatarHandler.fail_next_speak_count = 1
        retry_runtime = LiveRuntime(
            load_deals(PROJECT_ROOT / "data" / "deals.csv"),
            comment_queue_auto_start=False,
            avatar_speak_max_attempts=2,
            avatar_speak_retry_delay_seconds=0,
        )
        retry_runtime.set_avatar_source(retry_avatar_url)
        retry_status = retry_runtime.speak("avatar retry test")
        assert retry_status["avatar_command_state"] == "sent"
        assert retry_status["avatar_speak_attempt_count"] == 2
        assert retry_status["avatar_speak_retry_count"] == 1
        assert len(TestAvatarHandler.requests) == 2
        assert [event["event_type"] for event in retry_status["recent_events"]].count("avatar_speak_retry") == 1
    finally:
        retry_avatar_server.shutdown()
        retry_avatar_server.server_close()

    queue_avatar_server, queue_avatar_url = start_test_avatar_server()
    queue_runtime = LiveRuntime(
        load_deals(PROJECT_ROOT / "data" / "deals.csv"),
        comment_queue_auto_start=False,
    )
    try:
        queue_runtime.set_avatar_source(queue_avatar_url)
        queued_low = queue_runtime.ingest_live_comment("低优先级观众", "这个多少钱")
        queued_high = queue_runtime.ingest_live_comment("高优先级观众", "换商品 D002")
        assert queued_low["intent"]["queued"] is True
        assert queued_high["intent"]["queued"] is True
        assert queued_high["comment_queue_size"] == 2
        first_queued = queue_runtime.process_next_queued_comment()
        assert first_queued["intent"]["action"] == "switch_product"
        assert first_queued["active_deal_id"] == "D002"
        second_queued = queue_runtime.process_next_queued_comment()
        assert second_queued["intent"]["action"] == "answer_price"
        assert second_queued["comment_queue_processed_count"] == 2
        assert second_queued["comment_queue_size"] == 0
        assert TestAvatarHandler.requests[-1]["text"] == second_queued["current_text"]
    finally:
        queue_avatar_server.shutdown()
        queue_avatar_server.server_close()

    queue_db_path = PROJECT_ROOT / "output" / "self_check_comment_queue.db"
    if queue_db_path.exists():
        queue_db_path.unlink()
    queue_db = LiveDatabase(queue_db_path)
    try:
        queue_db.initialize()
        queue_db.upsert_deals(load_deals(PROJECT_ROOT / "data" / "deals.csv").values())
    finally:
        queue_db.close()
    persistent_queue_avatar_server, persistent_queue_avatar_url = start_test_avatar_server()
    try:
        persistent_runtime = LiveRuntime(
            load_deals(PROJECT_ROOT / "data" / "deals.csv"),
            live_state_db_path=queue_db_path,
            comment_queue_auto_start=False,
        )
        persistent_runtime.ingest_live_comment("持久队列观众", "换商品 D002")
        assert persistent_runtime.status()["comment_queue_size"] == 1
        restored_runtime = LiveRuntime(
            load_deals(PROJECT_ROOT / "data" / "deals.csv"),
            live_state_db_path=queue_db_path,
            comment_queue_auto_start=False,
        )
        restored_runtime.set_avatar_source(persistent_queue_avatar_url)
        assert restored_runtime.status()["comment_queue_size"] == 1
        restored_processed = restored_runtime.process_next_queued_comment()
        assert restored_processed["intent"]["action"] == "switch_product"
        assert restored_processed["active_deal_id"] == "D002"
        assert restored_processed["comment_queue_processed_count"] == 1
        restored_again = LiveRuntime(
            load_deals(PROJECT_ROOT / "data" / "deals.csv"),
            live_state_db_path=queue_db_path,
            comment_queue_auto_start=False,
        )
        assert restored_again.status()["comment_queue_size"] == 0

        paused_runtime = LiveRuntime(
            load_deals(PROJECT_ROOT / "data" / "deals.csv"),
            live_state_db_path=queue_db_path,
            comment_queue_auto_start=True,
        )
        paused_runtime.set_avatar_source(persistent_queue_avatar_url)
        paused_status = paused_runtime.pause_comment_queue()
        assert paused_status["comment_queue_paused"] is True
        paused_runtime.ingest_live_comment("暂停队列观众", "换商品 D002")
        assert paused_runtime.status()["comment_queue_size"] == 1
        assert paused_runtime.status()["active_deal_id"] == "D001"
        resumed_status = paused_runtime.resume_comment_queue()
        assert resumed_status["comment_queue_paused"] is False
        deadline = time.time() + 10
        while time.time() < deadline:
            current = paused_runtime.status()
            if current["active_deal_id"] == "D002" and current["comment_queue_processed_count"] >= 1:
                break
            time.sleep(0.1)
        assert current["active_deal_id"] == "D002"
        assert current["comment_queue_size"] == 0

        clear_runtime = LiveRuntime(
            load_deals(PROJECT_ROOT / "data" / "deals.csv"),
            live_state_db_path=queue_db_path,
            comment_queue_auto_start=False,
        )
        clear_runtime.ingest_live_comment("清空队列观众", "这个多少钱")
        assert clear_runtime.status()["comment_queue_size"] == 1
        cleared_status = clear_runtime.clear_comment_queue()
        assert cleared_status["comment_queue_size"] == 0
        assert cleared_status["comment_queue_cleared_count"] >= 1
        clear_restored = LiveRuntime(
            load_deals(PROJECT_ROOT / "data" / "deals.csv"),
            live_state_db_path=queue_db_path,
            comment_queue_auto_start=False,
        )
        assert clear_restored.status()["comment_queue_size"] == 0
    finally:
        persistent_queue_avatar_server.shutdown()
        persistent_queue_avatar_server.server_close()

    runtime.set_fallback(True)
    assert runtime.status()["fallback_state"] == "active"
    runtime.set_fallback(False)
    assert runtime.status()["fallback_state"] == "off"
    assert runtime.status()["avatar_state"] == "source-ready"

    console_html = render_console()
    assert "Promise.all([fetch('/api/status')" not in console_html
    assert "setInterval(refresh" not in console_html
    assert "refreshDeals().finally(pollStatus)" in console_html
    assert "data-target=\"guide\"" in console_html
    assert "data-target=\"logs\"" in console_html
    assert "data-target=\"system\"" in console_html
    assert "dealEditorForm" in console_html
    assert "saveDealFromForm" in console_html
    assert "dealEditorDealId" in console_html
    assert "dealImageInput" in console_html
    assert "uploadDealImage" in console_html
    assert "dealVideoInput" in console_html
    assert "uploadDealVideo" in console_html
    assert "dealImportCsv" in console_html
    assert "importDealCsv" in console_html
    assert "py scripts\\run_247.py" in console_html
    assert "py scripts\\init_database.py" in console_html
    assert "generateScriptForCurrentDeal" in console_html
    assert "scriptPreview" in console_html
    assert "handleComment" in console_html
    assert "intentPreview" in console_html
    assert "commentQueueSize" in console_html
    assert "commentQueueWorker" in console_html
    assert "commentQueueReceived" in console_html
    assert "commentQueueProcessed" in console_html
    assert "commentQueueDropped" in console_html
    assert "commentQueueCooldown" in console_html
    assert "commentQueuePreview" in console_html
    assert "commentQueuePaused" in console_html
    assert "pauseCommentQueue" in console_html
    assert "resumeCommentQueue" in console_html
    assert "clearCommentQueue" in console_html
    assert "renderCommentQueue" in console_html
    assert "metricAudio" in console_html
    assert "eventList" in console_html
    assert "persistedLogLine" in console_html
    assert "liveTaskState" in console_html
    assert "startLiveTask" in console_html
    assert "tickLiveTask" in console_html
    assert "stopLiveTask" in console_html
    assert "avatarJobState" in console_html
    assert "refreshAvatarJobStatus" in console_html
    assert "rtmpPlanPreview" in console_html
    assert "previewRtmpPlan" in console_html
    assert "FFmpeg:" in console_html
    assert "Missing:" in console_html

    server = build_server(PROJECT_ROOT, port=0, avatar_source_url="http://127.0.0.1:9000/avatar")
    try:
        assert server.RequestHandlerClass.runtime.status()["avatar_source_url"] == "http://127.0.0.1:9000/avatar"
        assert server.RequestHandlerClass.runtime.status()["avatar_state"] == "source-ready"
    finally:
        server.server_close()

    event_log_path = PROJECT_ROOT / "output" / "self_check_events.jsonl"
    if event_log_path.exists():
        event_log_path.unlink()
    log_server = build_server(PROJECT_ROOT, port=0, event_log_path=event_log_path)
    log_base_url = start_threaded_server(log_server)
    try:
        log_server.RequestHandlerClass.runtime.add_comment("log persistence check", "tester")
        assert event_log_path.exists()
        log_lines = event_log_path.read_text(encoding="utf-8").splitlines()
        assert any("comment_received" in line for line in log_lines)
        persisted_events = get_json(f"{log_base_url}/api/logs/events")
        assert persisted_events["log_path"].endswith("self_check_events.jsonl")
        assert persisted_events["events"][-1]["event_type"] == "comment_received"
    finally:
        log_server.shutdown()
        log_server.server_close()

    db_path = PROJECT_ROOT / "output" / "self_check_realtime.db"
    if db_path.exists():
        db_path.unlink()
    db = LiveDatabase(db_path)
    try:
        db.initialize()
        db.upsert_deals(load_deals(PROJECT_ROOT / "data" / "deals.csv").values())
    finally:
        db.close()
    db_avatar_server, db_avatar_url = start_test_avatar_server()
    db_server = build_server(PROJECT_ROOT, port=0, db_path=db_path, avatar_source_url=db_avatar_url)
    db_base_url = start_threaded_server(db_server)
    try:
        assert db_server.RequestHandlerClass.runtime.status()["active_deal_id"] == "D001"
        assert len(db_server.RequestHandlerClass.runtime.list_deals()) == 3
        saved_deal = post_json(
            f"{db_base_url}/api/deals/upsert",
            {
                "deal_id": "D900",
                "merchant_name": "测试小馆",
                "title": "双人牛肉面套餐",
                "category": "美食团购券",
                "description": "适合工作日午餐的本地套餐。",
                "highlights": "出餐快;汤底稳定;门店近",
                "price": "39.9",
                "original_price": "58",
                "discount_info": "直播间团购价39.9元",
                "package_items": "牛肉面2碗/小菜2份",
                "address": "测试路1号",
                "business_area": "测试商圈",
                "valid_time": "购买后15天内有效",
                "reservation_required": "无需预约",
                "refund_policy": "未使用可退",
                "target_people": "附近上班族;双人简餐",
                "forbidden_terms": "全网最低",
                "live_priority": 99,
                "enabled": True,
            },
        )
        assert saved_deal["deal"]["deal_id"] == "D900"
        assert saved_deal["deal"]["live_priority"] == 99
        assert len(db_server.RequestHandlerClass.runtime.list_deals()) == 4
        assert "D900" in [deal["deal_id"] for deal in get_json(f"{db_base_url}/api/deals")["deals"]]
        imported = post_json(
            f"{db_base_url}/api/deals/import",
            {
                "format": "csv",
                "content": "\n".join(
                    [
                        "deal_id,merchant_name,title,price,original_price,package_items,address,business_area,valid_time,reservation_required,holiday_policy,refund_policy,parking,phone,highlights,forbidden_terms,faq_json,image_paths,video_paths,category,description,discount_info,target_people,live_priority,enabled",
                        "D910,Import Shop,Priority Hotpot,88,128,hotpot set,Test Road,Test Area,30 days,book first,holiday ok,unused refundable,parking,13800000910,hot item,lowest,,/media/deals/D910/cover.png,/media/deals/D910/clip.mp4,food,imported high priority deal,live price 88,friends,120,true",
                        "D911,Import Shop,Disabled Steak,168,228,steak set,Test Road,Test Area,30 days,book first,holiday ok,unused refundable,parking,13800000911,disabled item,lowest,,,food,disabled imported deal,live price 168,couples,130,false",
                        "D912,Import Shop,Lower Dessert,38,58,dessert set,Test Road,Test Area,30 days,no booking,holiday ok,unused refundable,parking,13800000912,lower item,lowest,,,food,lower priority imported deal,live price 38,couples,50,true",
                    ]
                ),
            },
        )
        assert imported["imported_count"] == 3
        assert imported["deal_ids"] == ["D910", "D911", "D912"]
        imported_deals = get_json(f"{db_base_url}/api/deals")["deals"]
        assert len(imported_deals) == 7
        assert next(deal for deal in imported_deals if deal["deal_id"] == "D911")["enabled"] is False
        media_upload = post_json(
            f"{db_base_url}/api/deals/media",
            {
                "deal_id": "D900",
                "kind": "image",
                "filename": "cover.png",
                "content_base64": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII=",
            },
        )
        assert media_upload["deal"]["deal_id"] == "D900"
        assert media_upload["media_url"].startswith("/media/deals/D900/")
        assert media_upload["media_url"] in media_upload["deal"]["image_paths"]
        media_bytes = get_bytes(f"{db_base_url}{media_upload['media_url']}")
        assert media_bytes.startswith(b"\x89PNG")
        video_upload = post_json(
            f"{db_base_url}/api/deals/media",
            {
                "deal_id": "D900",
                "kind": "video",
                "filename": "clip.mp4",
                "content_base64": "AAAAHGZ0eXBpc29tAAACAGlzb21pc28ybXA0MQ==",
            },
        )
        assert video_upload["media_url"] == "/media/deals/D900/clip.mp4"
        assert video_upload["media_url"] in video_upload["deal"]["video_paths"]
        video_bytes = get_bytes(f"{db_base_url}{video_upload['media_url']}")
        assert b"ftyp" in video_bytes[:16]
        post_json(f"{db_base_url}/api/deals/switch", {"deal_id": "D900"})
        obs_card_html = get_text(f"{db_base_url}/obs/card")
        assert media_upload["media_url"] in obs_card_html
        assert video_upload["media_url"] in obs_card_html
        assert "obs-card-image" in obs_card_html
        assert "obs-card-video" in obs_card_html
        reopened_db = LiveDatabase(db_path)
        try:
            reopened_db.initialize()
            persisted_deal = reopened_db.get_deal("D900")
            assert persisted_deal is not None
            assert persisted_deal.title == "双人牛肉面套餐"
            assert persisted_deal.enabled is True
            assert media_upload["media_url"] in persisted_deal.image_paths
            assert video_upload["media_url"] in persisted_deal.video_paths
            imported_deal = reopened_db.get_deal("D910")
            assert imported_deal is not None
            assert imported_deal.live_priority == 120
            assert imported_deal.enabled is True
            disabled_import = reopened_db.get_deal("D911")
            assert disabled_import is not None
            assert disabled_import.enabled is False
        finally:
            reopened_db.close()
        generated = post_json(f"{db_base_url}/api/scripts/generate", {"deal_id": "D001"})
        again = post_json(f"{db_base_url}/api/scripts/generate", {"deal_id": "D001"})
        assert generated["script_id"] == again["script_id"]
        assert generated["deal_id"] == "D001"
        assert len(generated["segments"]) >= 5
        live_started = post_json(f"{db_base_url}/api/live/start", {"deal_id": "D001"})
        assert live_started["live_task_state"] == "running"
        assert live_started["live_task_deal_id"] == "D001"
        assert live_started["live_task_queue_size"] >= 5
        first_tick = post_json(f"{db_base_url}/api/live/tick", {})
        assert first_tick["speaking_state"] == "speaking"
        assert first_tick["live_task_last_segment_id"]
        assert first_tick["live_task_next_tick_at"] > first_tick["updated_at"]
        assert first_tick["live_task_next_tick_delay_seconds"] >= 1
        assert first_tick["live_task_queue_size"] == live_started["live_task_queue_size"] - 1
        assert first_tick["recent_events"][-1]["event_type"] == "live_task_tick"
        recovered_server = build_server(PROJECT_ROOT, port=0, db_path=db_path)
        try:
            recovered_status = recovered_server.RequestHandlerClass.runtime.status()
            assert recovered_status["live_task_state"] == "running"
            assert recovered_status["live_task_deal_id"] == "D001"
            assert recovered_status["live_task_last_segment_id"] == first_tick["live_task_last_segment_id"]
            assert recovered_status["live_task_queue_size"] == first_tick["live_task_queue_size"]
            assert recovered_status["live_task_loop_count"] == first_tick["live_task_loop_count"]
            assert recovered_status["live_task_next_tick_at"] == first_tick["live_task_next_tick_at"]
            assert recovered_status["recent_events"][-1]["event_type"] == "live_task_restored"
        finally:
            recovered_server.server_close()
        blocking_avatar_server, blocking_avatar_url = start_test_avatar_server()
        try:
            TestAvatarHandler.job_statuses = ["running", "ready"]
            guard_server = build_server(PROJECT_ROOT, port=0, db_path=db_path, avatar_source_url=blocking_avatar_url)
            guard_base_url = start_threaded_server(guard_server)
            try:
                post_json(f"{guard_base_url}/api/live/start", {"deal_id": "D001"})
                guarded_first_tick = post_json(f"{guard_base_url}/api/live/tick", {})
                assert guarded_first_tick["avatar_job_state"] == "accepted"
                assert post_status_code(f"{guard_base_url}/api/live/tick", {}) == 400
                refreshed_guard = post_json(f"{guard_base_url}/api/avatar/job/status", {})
                assert refreshed_guard["avatar_job_state"] == "ready"
                guarded_second_tick = post_json(f"{guard_base_url}/api/live/tick", {})
                assert guarded_second_tick["live_task_last_segment_id"]
            finally:
                guard_server.shutdown()
                guard_server.server_close()
        finally:
            blocking_avatar_server.shutdown()
            blocking_avatar_server.server_close()
        rtmp_plan = post_json(
            f"{db_base_url}/api/rtmp/plan",
            {
                "enabled": True,
                "base_url": "rtmp://push.example.com/live",
                "stream_key": "super-secret-stream-key",
                "capture_mode": "gdigrab",
                "capture_target": "AI Live Program",
                "audio_source": "Microphone Array",
                "ffmpeg_path": "ffmpeg",
            },
        )
        rtmp_plan_text = json.dumps(rtmp_plan, ensure_ascii=False)
        assert rtmp_plan["ok"] is True
        assert rtmp_plan["enabled"] is True
        assert rtmp_plan["missing"] == []
        assert rtmp_plan["ffmpeg"]["path"] == "ffmpeg"
        assert rtmp_plan["ffmpeg"]["available"] is True
        assert "ffmpeg" in rtmp_plan["command_preview"][0]
        assert "title=AI Live Program" in rtmp_plan["command_preview"]
        assert "super-secret-stream-key" not in rtmp_plan_text
        assert "****" in rtmp_plan_text
        bad_rtmp_plan = post_json(
            f"{db_base_url}/api/rtmp/plan",
            {"enabled": True, "base_url": "rtmp://push.example.com/live", "capture_mode": "gdigrab"},
        )
        assert bad_rtmp_plan["ok"] is False
        assert "RTMP_STREAM_KEY or RTMP_URL" in bad_rtmp_plan["missing"]
        priority_started = post_json(f"{db_base_url}/api/live/start", {"deal_id": "D910"})
        assert priority_started["live_task_deal_id"] == "D910"
        priority_rotated = priority_started
        for _ in range(10):
            priority_rotated = post_json(f"{db_base_url}/api/live/tick", {})
            if priority_rotated["active_deal_id"] != "D910":
                break
        assert priority_rotated["active_deal_id"] == "D900"
        assert priority_rotated["active_deal_id"] != "D911"
        post_json(f"{db_base_url}/api/live/start", {"deal_id": "D001"})
        rotated = first_tick
        for _ in range(10):
            rotated = post_json(f"{db_base_url}/api/live/tick", {})
            if rotated["active_deal_id"] != "D001":
                break
        assert rotated["active_deal_id"] == "D002"
        assert rotated["live_task_state"] == "running"
        assert rotated["live_task_queue_size"] > 0
        stopped = post_json(f"{db_base_url}/api/live/stop", {})
        assert stopped["live_task_state"] == "stopped"
        intent = post_json(f"{db_base_url}/api/comments/handle", {"text": "换商品 D002", "author": "测试观众"})
        assert intent["intent"]["action"] == "switch_product"
        assert intent["intent"]["target_deal_id"] == "D002"
        assert intent["active_deal_id"] == "D002"
        avatar_request_count = len(TestAvatarHandler.requests)
        qa_intent = post_json(f"{db_base_url}/api/comments/handle", {"text": "这个多少钱", "author": "测试观众"})
        assert qa_intent["intent"]["action"] == "answer_price"
        assert qa_intent["active_deal_id"] == "D002"
        assert qa_intent["speaking_state"] == "speaking"
        assert qa_intent["avatar_command_state"] == "sent"
        assert len(TestAvatarHandler.requests) == avatar_request_count + 1
        assert TestAvatarHandler.requests[-1]["text"] == qa_intent["current_text"]

        cooldown_request_count = len(TestAvatarHandler.requests)
        skipped_intent = post_json(f"{db_base_url}/api/comments/handle", {"text": "有什么优惠", "author": "测试观众"})
        assert skipped_intent["intent"]["action"] == "answer_discount"
        assert skipped_intent["intent"]["handled"] is False
        assert skipped_intent["intent"]["skip_reason"] == "cooldown"
        assert skipped_intent["comment_intent_skip_count"] >= 1
        assert len(TestAvatarHandler.requests) == cooldown_request_count

        f2_status = db_server.RequestHandlerClass.runtime.ingest_live_comment("F2观众", "换商品 D001")
        assert f2_status["intent"]["action"] == "switch_product"
        assert f2_status["intent"]["queued"] is True
        assert f2_status["intent"]["handled"] is False
        deadline = time.time() + 10
        while time.time() < deadline:
            f2_processed = db_server.RequestHandlerClass.runtime.status()
            if f2_processed["active_deal_id"] == "D001" and f2_processed["comment_queue_processed_count"] >= 1:
                break
            time.sleep(0.1)
        assert f2_processed["active_deal_id"] == "D001"
        assert len(TestAvatarHandler.requests) == cooldown_request_count + 1
    finally:
        db_server.shutdown()
        db_server.server_close()
        db_avatar_server.shutdown()
        db_avatar_server.server_close()

    auth_server = build_server(PROJECT_ROOT, port=0, admin_token="secret-token")
    auth_base_url = start_threaded_server(auth_server)
    try:
        assert get_status_code(f"{auth_base_url}/api/status") == 401
        assert get_status_code(f"{auth_base_url}/api/status", token="wrong") == 401
        assert get_status_code(f"{auth_base_url}/api/status", token="secret-token") == 200
        assert get_status_code(f"{auth_base_url}/obs/status") == 200
    finally:
        auth_server.shutdown()
        auth_server.server_close()

    print("realtime self-check passed")


if __name__ == "__main__":
    main()
