from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from typing import Callable, Mapping


DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0"
)


@dataclass(frozen=True)
class F2DanmakuConfig:
    enabled: bool = False
    live_id: str = ""
    cookie: str = ""
    user_agent: str = DEFAULT_USER_AGENT
    show_message: bool = False

    @classmethod
    def from_mapping(cls, values: Mapping[str, str]) -> "F2DanmakuConfig":
        provider = _str(values, "DANMAKU_PROVIDER", "mock").lower()
        return cls(
            enabled=provider == "f2" or _bool(values, "DANMAKU_ENABLED", False),
            live_id=_str(values, "DOUYIN_LIVE_ID", ""),
            cookie=_str(values, "DOUYIN_COOKIE", ""),
            user_agent=_str(values, "DOUYIN_USER_AGENT", DEFAULT_USER_AGENT) or DEFAULT_USER_AGENT,
            show_message=_bool(values, "DANMAKU_SHOW_MESSAGE", False),
        )

    @property
    def provider(self) -> str:
        return "f2" if self.enabled else "mock"

    @property
    def connection_state(self) -> str:
        if not self.enabled:
            return "mock"
        if not self.live_id:
            return "f2-missing-live-id"
        return "f2-configured"


@dataclass(frozen=True)
class NormalizedDanmaku:
    author: str
    text: str
    raw: dict[str, object]


def normalize_chat_message(payload: Mapping[str, object]) -> NormalizedDanmaku | None:
    text = str(payload.get("content") or payload.get("text") or "").strip()
    if not text:
        return None

    user = payload.get("user")
    if not isinstance(user, Mapping):
        common = payload.get("common")
        user = common.get("user") if isinstance(common, Mapping) else {}
    author = _first_text(user if isinstance(user, Mapping) else {}, ("nickname", "display_id", "id")) or "viewer"
    return NormalizedDanmaku(author=author, text=text, raw=dict(payload))


class F2DouyinDanmakuClient:
    def __init__(
        self,
        config: F2DanmakuConfig,
        on_comment: Callable[[NormalizedDanmaku], None],
        on_state: Callable[[str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ):
        self.config = config
        self.on_comment = on_comment
        self.on_state = on_state or (lambda state: None)
        self.on_error = on_error or (lambda message: None)
        self._thread: threading.Thread | None = None
        self._stop_requested = threading.Event()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if not self.config.enabled:
            raise ValueError("F2 danmaku is not enabled.")
        if not self.config.live_id:
            raise ValueError("DOUYIN_LIVE_ID is required for F2 danmaku.")
        if self.running:
            return
        self._stop_requested.clear()
        self._thread = threading.Thread(target=self._thread_main, name="f2-douyin-danmaku", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_requested.set()
        self.on_state("f2-stopping")

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception as error:  # pragma: no cover - depends on network and f2 internals.
            self.on_state("f2-error")
            self.on_error(f"F2 danmaku failed: {error}")

    async def _run(self) -> None:
        DouyinHandler, DouyinWebSocketCrawler, TokenManager = _load_f2()
        http_kwargs = self._http_kwargs(TokenManager)
        wss_kwargs = self._wss_kwargs()
        callbacks = self._callbacks(DouyinWebSocketCrawler)

        self.on_state("f2-connecting")
        user = await DouyinHandler(http_kwargs).fetch_query_user()
        room = await DouyinHandler(http_kwargs).fetch_user_live_videos(self.config.live_id)
        if getattr(room, "live_status", None) != 2:
            self.on_state("f2-not-live")
            return

        live_im = await DouyinHandler(http_kwargs).fetch_live_im(
            room_id=room.room_id,
            unique_id=user.user_unique_id,
        )
        if self._stop_requested.is_set():
            self.on_state("f2-stopped")
            return

        self.on_state("f2-connected")
        await DouyinHandler(wss_kwargs).fetch_live_danmaku(
            room_id=room.room_id,
            user_unique_id=user.user_unique_id,
            internal_ext=live_im.internal_ext,
            cursor=live_im.cursor,
            wss_callbacks=callbacks,
        )
        self.on_state("f2-stopped")

    def _http_kwargs(self, token_manager: object) -> dict[str, object]:
        cookie = self.config.cookie
        if not cookie:
            gen_ttwid = getattr(token_manager, "gen_ttwid")
            cookie = f'ttwid={gen_ttwid()}; __live_version__=%221.1.2.6631%22; live_use_vvc=%22false%22;'
        return {
            "headers": {
                "User-Agent": self.config.user_agent,
                "Referer": "https://www.douyin.com/",
                "Content-Type": "application/protobuffer;",
            },
            "proxies": {"http://": None, "https://": None},
            "timeout": 10,
            "cookie": cookie,
        }

    def _wss_kwargs(self) -> dict[str, object]:
        return {
            "headers": {
                "User-Agent": self.config.user_agent,
                "Upgrade": "websocket",
                "Connection": "Upgrade",
            },
            "proxies": {"http://": None, "https://": None},
            "timeout": 10,
            "show_message": self.config.show_message,
            "cookie": "",
        }

    def _callbacks(self, crawler: object) -> dict[str, object]:
        async def chat_message(data: bytes) -> dict[str, object]:
            base_callback = getattr(crawler, "WebcastChatMessage")
            payload = await base_callback(data)
            normalized = normalize_chat_message(payload)
            if normalized:
                self.on_comment(normalized)
            return payload

        callback_names = [
            "WebcastRoomMessage",
            "WebcastLikeMessage",
            "WebcastMemberMessage",
            "WebcastGiftMessage",
            "WebcastSocialMessage",
            "WebcastRoomUserSeqMessage",
            "WebcastUpdateFanTicketMessage",
            "WebcastCommonTextMessage",
            "WebcastProductChangeMessage",
            "WebcastLiveShoppingMessage",
            "WebcastLiveEcomGeneralMessage",
        ]
        callbacks = {
            name: getattr(crawler, name)
            for name in callback_names
            if hasattr(crawler, name)
        }
        callbacks["WebcastChatMessage"] = chat_message
        return callbacks


def _load_f2() -> tuple[object, object, object]:
    try:
        from f2.apps.douyin.crawler import DouyinWebSocketCrawler
        from f2.apps.douyin.handler import DouyinHandler
        from f2.apps.douyin.utils import TokenManager
    except ImportError as error:
        raise RuntimeError("f2 is not installed. Run: pip install f2") from error
    return DouyinHandler, DouyinWebSocketCrawler, TokenManager


def _str(values: Mapping[str, str], key: str, default: str) -> str:
    return str(values.get(key, default)).strip()


def _bool(values: Mapping[str, str], key: str, default: bool) -> bool:
    raw = _str(values, key, "")
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def _first_text(values: Mapping[str, object], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = values.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""
