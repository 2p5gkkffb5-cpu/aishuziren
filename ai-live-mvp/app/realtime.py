from __future__ import annotations

import html
import json
import threading
import time
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.models import Deal
from app.product_store import load_deals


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


class LiveRuntime:
    def __init__(self, deals: dict[str, Deal], max_comments: int = 50):
        if not deals:
            raise ValueError("At least one deal is required.")
        self.deals = deals
        self.max_comments = max_comments
        self._lock = threading.RLock()
        self._comment_seq = 0
        self.active_deal_id = next(iter(deals))
        self.comments: list[LiveComment] = []
        self.current_text = "实时数字人待机中。"
        self.speaking_state = "idle"
        self.avatar_state = "placeholder-ready"
        self.avatar_source_url = ""
        self.fallback_state = "off"
        self.comment_connection_state = "mock"
        self.latest_error = ""
        self.updated_at = time.time()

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
                "current_text": self.current_text,
                "speaking_state": self.speaking_state,
                "avatar_state": self.avatar_state,
                "avatar_source_url": self.avatar_source_url,
                "fallback_state": self.fallback_state,
                "comment_connection_state": self.comment_connection_state,
                "latest_error": self.latest_error,
                "updated_at": self.updated_at,
            }

    def switch_deal(self, deal_id: str) -> dict[str, object]:
        deal_id = deal_id.strip()
        with self._lock:
            if deal_id not in self.deals:
                self.latest_error = f"Unknown deal_id: {deal_id}"
                raise KeyError(self.latest_error)
            self.active_deal_id = deal_id
            deal = self.deals[deal_id]
            self.current_text = f"已切换到{deal.merchant_name}的{deal.title}。"
            self.latest_error = ""
            self.updated_at = time.time()
            return self.status()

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
            return self.status()

    def speak(self, text: str) -> dict[str, object]:
        text = text.strip()
        if not text:
            raise ValueError("Speak text is empty.")
        with self._lock:
            self.current_text = text
            self.speaking_state = "speaking"
            self.avatar_state = "source-speaking" if self.avatar_source_url else "placeholder-speaking"
            self.latest_error = ""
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
            self.latest_error = ""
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
            "highlights": deal.highlights,
        }


class RealtimeHandler(BaseHTTPRequestHandler):
    runtime: LiveRuntime

    def do_GET(self) -> None:
        path = urlparse(self.path).path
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
        elif path == "/api/deals":
            self._send_json({"deals": self.runtime.list_deals()})
        elif path == "/api/status":
            self._send_json(self.runtime.status())
        else:
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            payload = self._read_payload()
            if path == "/api/deals/switch":
                self._send_json(self.runtime.switch_deal(str(payload.get("deal_id", ""))))
            elif path == "/api/comments/mock":
                self._send_json(
                    self.runtime.add_comment(
                        str(payload.get("text", "")),
                        str(payload.get("author", "观众")),
                    )
                )
            elif path == "/api/speak":
                self._send_json(self.runtime.speak(str(payload.get("text", ""))))
            elif path == "/api/fallback/on":
                self._send_json(self.runtime.set_fallback(True))
            elif path == "/api/fallback/off":
                self._send_json(self.runtime.set_fallback(False))
            elif path == "/api/avatar/source":
                self._send_json(self.runtime.set_avatar_source(str(payload.get("source_url", ""))))
            else:
                self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except (KeyError, ValueError) as error:
            self._send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)

    def log_message(self, format: str, *args: object) -> None:
        return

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


def build_server(project_root: Path, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    deals = load_deals(project_root / "data" / "deals.csv")
    runtime = LiveRuntime(deals)

    class Handler(RealtimeHandler):
        pass

    Handler.runtime = runtime
    return ThreadingHTTPServer((host, port), Handler)


def run_server(project_root: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    server = build_server(project_root, host, port)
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
  </nav>

  <section id="overview" class="view active" aria-labelledby="overview-title">
    <h2 id="overview-title">总览</h2>
    <div class="metrics">
      <div class="metric"><span>当前商品</span><strong id="metricDeal">-</strong></div>
      <div class="metric"><span>说话状态</span><strong id="metricSpeaking">-</strong></div>
      <div class="metric"><span>数字人</span><strong id="metricAvatar">-</strong></div>
      <div class="metric"><span>弹幕连接</span><strong id="metricComment">-</strong></div>
    </div>
    <div class="stage-layout">
      <div class="panel stage-panel">
        <h3>数字人画面</h3>
        <iframe id="avatarPreview" title="数字人画面预览" src="/obs/avatar"></iframe>
      </div>
      <div class="panel side-panel">
        <h3>当前讲解</h3>
        <p id="currentText" class="talk-text">-</p>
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
      </form>
      <div id="commentsList" class="comment-list"></div>
    </div>
  </section>

  <section id="speech" class="view" aria-labelledby="speech-title">
    <h2 id="speech-title">播报</h2>
    <div class="panel">
      <form class="stack" onsubmit="speak(event)">
        <label for="speakText">人工播报文本</label>
        <textarea id="speakText" rows="5" placeholder="输入要让数字人说的话"></textarea>
        <button type="submit">播报</button>
      </form>
    </div>
  </section>

  <section id="avatar" class="view" aria-labelledby="avatar-title">
    <h2 id="avatar-title">数字人</h2>
    <div class="split">
      <div class="panel">
        <h3>画面源</h3>
        <form class="stack" onsubmit="setAvatarSource(event)">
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
</main>
<script>
const POLL_MS = 2000;
let refreshTimer = null;
async function post(url, data = {}) {
  const res = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
  if (!res.ok) alert((await res.json()).error || '请求失败');
  await refreshStatus();
}
async function refreshDeals() {
  const deals = await fetch('/api/deals').then(r => r.json());
  const select = document.querySelector('#dealSelect');
  select.innerHTML = deals.deals.map(d => `<option value="${esc(d.deal_id)}">${esc(d.deal_id)} ${esc(d.merchant_name)} ${esc(d.title)}</option>`).join('');
}
async function refreshStatus() {
  const status = await fetch('/api/status').then(r => r.json());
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
  document.querySelector('#currentText').textContent = status.current_text;
  document.querySelector('#fallbackState').textContent = status.fallback_state === 'active' ? '兜底画面已开启' : '兜底画面未开启';
  const avatarInput = document.querySelector('#avatarSourceUrl');
  if (document.activeElement !== avatarInput) avatarInput.value = status.avatar_source_url || '';
  document.querySelector('#dealDetail').innerHTML = `
    <div><span>商家</span><strong>${esc(deal.merchant_name)}</strong></div>
    <div><span>套餐</span><strong>${esc(deal.title)}</strong></div>
    <div><span>价格</span><strong>¥${esc(deal.price)} / 原价 ¥${esc(deal.original_price)}</strong></div>
    <div><span>内容</span><strong>${esc(deal.package_items)}</strong></div>
    <div><span>地址</span><strong>${esc(deal.address)}</strong></div>
    <div><span>规则</span><strong>${esc(deal.valid_time)}，${esc(deal.reservation_required)}，${esc(deal.refund_policy)}</strong></div>
  `;
  const commentsHtml = status.recent_comments.slice().reverse().map(c => `<p><b>${esc(c.author)}</b><span>${esc(c.text)}</span></p>`).join('') || '<p class="muted">暂无弹幕</p>';
  document.querySelector('#commentsList').innerHTML = commentsHtml;
  document.querySelector('#overviewComments').innerHTML = commentsHtml;
  const select = document.querySelector('#dealSelect');
  select.value = status.active_deal_id;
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
function speak(e) { e.preventDefault(); post('/api/speak', {text: document.querySelector('#speakText').value}); document.querySelector('#speakText').value = ''; }
function comment(e) { e.preventDefault(); post('/api/comments/mock', {author: document.querySelector('#commentAuthor').value, text: document.querySelector('#commentText').value}); document.querySelector('#commentText').value = ''; }
function setAvatarSource(e) { e.preventDefault(); post('/api/avatar/source', {source_url: document.querySelector('#avatarSourceUrl').value}); }
function fallback(on) { post(on ? '/api/fallback/on' : '/api/fallback/off'); }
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
    return _page(
        "OBS Card",
        f"""
<main class="obs-card">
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
    .detail-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 16px; }}
    .detail-grid div {{ padding: 12px; background: rgba(0,0,0,0.18); border-radius: 6px; }}
    .obs-card {{ box-sizing: border-box; width: 520px; min-height: 360px; background: rgba(8,12,18,0.88); border: 2px solid rgba(255,255,255,0.22); }}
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
