from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.llm import LLMConfig, generate_text, is_llm_enabled
from app.models import Deal


class FakeDeepSeekHandler(BaseHTTPRequestHandler):
    requests: list[dict[str, object]] = []

    def do_POST(self) -> None:
        if self.path != "/chat/completions":
            self.send_response(404)
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        payload = json.loads(raw)
        self.requests.append(payload)

        body = json.dumps(
            {
                "choices": [
                    {
                        "message": {
                            "content": "这是一句 DeepSeek 生成的直播话术。"
                        }
                    }
                ]
            },
            ensure_ascii=False,
        ).encode("utf-8")

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def start_fake_deepseek() -> tuple[ThreadingHTTPServer, str]:
    FakeDeepSeekHandler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeDeepSeekHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


def sample_deal() -> Deal:
    return Deal(
        deal_id="DTEST",
        merchant_name="测试餐厅",
        title="双人套餐",
        price="99",
        original_price="168",
        package_items="招牌菜两份，饮品两杯",
        address="测试路 1 号",
        business_area="测试商圈",
        valid_time="周末可用",
        reservation_required="无需预约",
        holiday_policy="节假日可用",
        refund_policy="随时退",
        parking="有停车位",
        phone="10086",
        highlights="高性价比;适合聚餐",
        forbidden_terms="全网最低;绝对有效",
    )


def main() -> None:
    old_env = dict(os.environ)
    try:
        os.environ.pop("DEEPSEEK_API_KEY", None)
        os.environ.pop("LLM_API_KEY", None)
        os.environ.pop("LLM_PROVIDER", None)
        os.environ.pop("LLM_BASE_URL", None)
        os.environ.pop("LLM_MODEL", None)
        os.environ.pop("LLM_TEMPERATURE", None)
        with tempfile.TemporaryDirectory() as tmpdir:
            empty_env = Path(tmpdir) / ".env"
            empty_env.write_text("", encoding="utf-8")
            disabled = LLMConfig.from_env(empty_env)
            assert disabled.provider == "deepseek"
            assert disabled.model == "deepseek-v4-flash"
            assert disabled.base_url == "https://api.deepseek.com"
            assert not is_llm_enabled(disabled)

        with tempfile.TemporaryDirectory() as tmpdir:
            env_file = Path(tmpdir) / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "DEEPSEEK_API_KEY=file-key",
                        "LLM_BASE_URL=http://127.0.0.1:9999",
                        "LLM_MODEL=deepseek-v4-pro",
                    ]
                ),
                encoding="utf-8",
            )
            file_config = LLMConfig.from_env(env_file)
            assert file_config.api_key == "file-key"
            assert file_config.base_url == "http://127.0.0.1:9999"
            assert file_config.model == "deepseek-v4-pro"

        server, base_url = start_fake_deepseek()
        os.environ["DEEPSEEK_API_KEY"] = "test-key"
        os.environ["LLM_BASE_URL"] = base_url
        os.environ["LLM_MODEL"] = "deepseek-v4-pro"

        config = LLMConfig.from_env()
        assert is_llm_enabled(config)
        result = generate_text(
            system_prompt="你是直播间助手。",
            user_prompt="生成一句话术。",
            config=config,
            timeout_seconds=3,
        )
        assert result == "这是一句 DeepSeek 生成的直播话术。"
        assert FakeDeepSeekHandler.requests[-1]["model"] == "deepseek-v4-pro"
        assert FakeDeepSeekHandler.requests[-1]["messages"][0]["role"] == "system"

        from app.content import generate_answer

        segment = generate_answer(sample_deal(), "周末能用吗？", config=config)
        assert segment.text == "这是一句 DeepSeek 生成的直播话术。"

        server.shutdown()
        server.server_close()
    finally:
        os.environ.clear()
        os.environ.update(old_env)

    print("llm self-check passed")


if __name__ == "__main__":
    main()
