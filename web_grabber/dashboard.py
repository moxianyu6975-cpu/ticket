import html
import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .core import DEFAULT_CONFIG, merge_config


ROOT = Path(__file__).resolve().parent.parent
LOCAL_CONFIG = ROOT / "config" / "web_dashboard.local.json"


def parse_keyword_lines(value):
    items = []
    for line in (value or "").replace(",", "\n").splitlines():
        item = line.strip()
        if item:
            items.append(item)
    return items


def build_config_from_form(form):
    mode = form.get("mode", "web")
    # Load existing config to preserve fields not in current form view
    existing = load_dashboard_config()
    existing["mode"] = mode
    existing["platform"] = form.get("platform", existing.get("platform", "damai"))
    existing["target_url"] = form.get("target_url", "")
    existing["user_data_dir"] = form.get("user_data_dir", ".browser-profile/damai")
    existing["headless"] = form.get("headless") == "on"
    existing["poll_interval_ms"] = int(form.get("poll_interval_ms") or DEFAULT_CONFIG["poll_interval_ms"])
    existing["max_runtime_sec"] = int(form.get("max_runtime_sec") or DEFAULT_CONFIG["max_runtime_sec"])
    existing["target_date"] = form.get("target_date", "").strip()
    existing["target_price"] = form.get("target_price", "").strip()
    existing["target_city"] = form.get("target_city", "").strip()
    existing["target_dates"] = parse_keyword_lines(form.get("target_dates", ""))
    existing["target_prices"] = parse_keyword_lines(form.get("target_prices", ""))
    existing["buyer_names"] = parse_keyword_lines(form.get("buyer_names", ""))
    existing["flow_mode"] = form.get("flow_mode", "auto")
    existing["submit_mode"] = form.get("submit_mode", "manual_submit")
    existing["auto_submit"] = form.get("submit_mode") == "auto_submit"
    existing["custom_buy_keywords"] = parse_keyword_lines(form.get("custom_buy_keywords", ""))
    existing["buy_keywords"] = parse_keyword_lines(form.get("buy_keywords", "")) or DEFAULT_CONFIG["buy_keywords"]
    existing["submit_keywords"] = parse_keyword_lines(form.get("submit_keywords", "")) or DEFAULT_CONFIG["submit_keywords"]
    existing["payment_keywords"] = parse_keyword_lines(form.get("payment_keywords", "")) or DEFAULT_CONFIG["payment_keywords"]
    # Mobile-specific — only update if fields are present in form, otherwise preserve existing
    if "appium_server_url" in form:
        existing["appium_server_url"] = form.get("appium_server_url", "http://127.0.0.1:4723")
    if "appium_command" in form:
        existing["appium_command"] = form.get("appium_command", "").strip()
    if "search_keyword" in form:
        existing["search_keyword"] = form.get("search_keyword", "").strip()
    # monitor_only: unchecked checkboxes are NOT sent in form data, so default to False
    existing["monitor_only"] = form.get("monitor_only") == "on"
    if "price_index" in form:
        existing["price_index"] = int(form.get("price_index") or 0)
    if "max_retries" in form:
        existing["max_retries"] = int(form.get("max_retries") or 3)
    if "device_name" in form:
        existing["device_name"] = form.get("device_name", "").strip()
    if "platform_version" in form:
        existing["platform_version"] = form.get("platform_version", "").strip()
    return merge_config(existing)


def load_dashboard_config():
    if LOCAL_CONFIG.exists():
        return merge_config(json.loads(LOCAL_CONFIG.read_text(encoding="utf-8")))
    return merge_config({"target_url": ""})


def save_dashboard_config(config):
    LOCAL_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_CONFIG.write_text(
        json.dumps(config, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


class Runner:
    def __init__(self):
        self.process = None
        self.lines = []
        self.lock = threading.Lock()
        self.running_mode = None

    def is_running(self):
        return self.process is not None and self.process.poll() is None

    def start(self, config_path):
        if self.is_running():
            return False, "脚本已经在运行 ({} 模式)".format(self.running_mode or "未知")

        config = load_dashboard_config()
        mode = config.get("mode", "web")

        cmd = self.build_command(mode, config_path)
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        self.process = subprocess.Popen(
            cmd,
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        self.running_mode = mode
        self._append("[DASHBOARD] 已启动脚本 (mode={})".format(mode))
        self._append("[DASHBOARD] 命令: {}".format(" ".join(str(part) for part in cmd)))
        threading.Thread(target=self._pump_output, daemon=True).start()
        return True, "已启动 {} 模式".format(mode)

    def build_command(self, mode, config_path):
        if mode == "mobile":
            script = ROOT / "run_mobile_grabber.py"
        else:
            script = ROOT / "run_web_grabber.py"
        return [sys.executable, "-u", str(script), "--config", str(config_path)]

    def stop(self):
        if not self.is_running():
            self.running_mode = None
            return False, "脚本未运行"
        self.process.terminate()
        stopped_mode = self.running_mode
        self._append("[DASHBOARD] 已停止脚本 ({} 模式)".format(stopped_mode or "未知"))
        self.running_mode = None
        return True, "已停止 {} 模式".format(stopped_mode or "")

    def snapshot(self):
        with self.lock:
            return list(self.lines[-300:])

    def _append(self, line):
        with self.lock:
            timestamp = time.strftime("%H:%M:%S")
            self.lines.append("[{}] {}".format(timestamp, line.rstrip()))

    def _pump_output(self):
        if not self.process or not self.process.stdout:
            return
        for line in self.process.stdout:
            self._append(line)
        self._append("[DASHBOARD] 脚本进程已退出")


RUNNER = Runner()


def textarea_value(config, key):
    return "\n".join(config.get(key) or [])


def render_page(message=""):
    config = load_dashboard_config()
    logs = "\n".join(RUNNER.snapshot())
    mode = config.get("mode", "web")
    running = RUNNER.is_running()
    status_parts = ["运行中" if running else "未运行"]
    if running:
        running_mode = getattr(RUNNER, "running_mode", mode)
        status_parts.append("({})".format(running_mode))
    status = " ".join(status_parts)

    def esc(value):
        return html.escape("" if value is None else str(value), quote=True)

    body = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>抢票辅助控制台</title>
  <style>
    body { margin: 0; font-family: Arial, "Microsoft YaHei", sans-serif; background: #f4f6f8; color: #1f2933; }
    header { background: #18202a; color: white; padding: 16px 24px; }
    main { max-width: 1120px; margin: 0 auto; padding: 20px; display: grid; grid-template-columns: 1fr 420px; gap: 16px; }
    section { background: white; border: 1px solid #dde3ea; border-radius: 8px; padding: 16px; }
    label { display: block; margin: 12px 0 6px; font-weight: 600; }
    input, select, textarea { width: 100%; box-sizing: border-box; border: 1px solid #c8d1dc; border-radius: 6px; padding: 9px; font-size: 14px; }
    textarea { min-height: 90px; resize: vertical; }
    .row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    .actions { display: flex; gap: 10px; margin-top: 16px; flex-wrap: wrap; }
    button { border: 0; border-radius: 6px; padding: 10px 14px; cursor: pointer; font-weight: 700; }
    .primary { background: #0b6bcb; color: white; }
    .danger { background: #c62828; color: white; }
    .ghost { background: #e8eef5; color: #1f2933; }
    .status { font-weight: 700; color: #0b6bcb; }
    .message { color: #0f7b49; min-height: 20px; }
    pre { background: #111827; color: #d1e7dd; padding: 12px; border-radius: 6px; min-height: 420px; overflow: auto; white-space: pre-wrap; }
    .hint { font-size: 12px; color: #66788a; line-height: 1.5; }
    .mode-switch { display: flex; gap: 0; margin: 12px 0; border: 2px solid #0b6bcb; border-radius: 8px; overflow: hidden; }
    .mode-switch label { flex: 1; text-align: center; padding: 12px 16px; margin: 0; font-weight: 700; font-size: 15px; cursor: pointer; background: white; color: #555; transition: all 0.2s; border: none; }
    .mode-switch input[type="radio"] { display: none; }
    .mode-switch label.active { background: #0b6bcb; color: white; }
    .mode-badge { display: inline-block; padding: 2px 10px; border-radius: 12px; font-size: 13px; font-weight: 700; margin-left: 8px; }
    .mode-badge.web { background: #0b6bcb; color: white; }
    .mode-badge.mobile { background: #e65100; color: white; }
    .web-only, .mobile-only { transition: opacity 0.2s; }
    @media (max-width: 900px) { main { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <header>
    <h2>抢票辅助控制台 <span class="mode-badge __MODE_CLASS__">__MODE_LABEL__</span></h2>
    <div>状态：<span class="status">__STATUS__</span></div>
  </header>
  <main>
    <section>
      <div class="message">__MESSAGE__</div>
      <form method="post" action="/save">
        <label>运行模式</label>
        <div class="mode-switch">
          <label class="__MODE_WEB_ACTIVE__" onclick="document.getElementById('mode-web').checked=true;toggleMode();this.parentNode.querySelector('.active')?.classList.remove('active');this.classList.add('active');">🖥️ Web 浏览器模式</label>
          <label class="__MODE_MOBILE_ACTIVE__" onclick="document.getElementById('mode-mobile').checked=true;toggleMode();this.parentNode.querySelector('.active')?.classList.remove('active');this.classList.add('active');">📱 Mobile 移动端模式</label>
          <input type="radio" id="mode-web" name="mode" value="web" __MODE_WEB__ style="display:none">
          <input type="radio" id="mode-mobile" name="mode" value="mobile" __MODE_MOBILE__ style="display:none">
        </div>

        <div class="web-only" id="web-section">
          <label>平台</label>
          <select name="platform">
            <option value="damai" __DAMAI_SELECTED__>大麦</option>
            <option value="maoyan" __MAOYAN_SELECTED__>猫眼</option>
          </select>
          <label>目标页面 URL</label>
          <input name="target_url" value="__TARGET_URL__" placeholder="粘贴具体演出页面链接">
          <div class="row">
            <div>
              <label>浏览器资料夹</label>
              <input name="user_data_dir" value="__USER_DATA_DIR__">
            </div>
            <div>
              <label>监测间隔 ms</label>
              <input name="poll_interval_ms" value="__POLL_INTERVAL__">
            </div>
          </div>
          <div class="row">
            <div>
              <label>最长运行秒数</label>
              <input name="max_runtime_sec" value="__MAX_RUNTIME__">
            </div>
            <div>
              <label>流程模式</label>
              <select name="flow_mode">
                <option value="auto" __FLOW_AUTO__>自动流程 + 关键词兜底</option>
                <option value="selector_only" __FLOW_SELECTOR__>只用平台流程</option>
                <option value="keyword_only" __FLOW_KEYWORD__>只用关键词</option>
              </select>
            </div>
          </div>
        </div>

        <div class="mobile-only" id="mobile-section">
          <label>Appium 服务器地址</label>
          <input name="appium_server_url" value="__APPIUM_URL__" placeholder="http://127.0.0.1:4723">
          <label>Appium 命令/路径（可空）</label>
          <input name="appium_command" value="__APPIUM_COMMAND__" placeholder="例如 C:\\Users\\你\\AppData\\Roaming\\npm\\appium.cmd">
          <p class="hint">如果 dashboard 找不到 Appium，在 PowerShell 运行 <code>(Get-Command appium).Source</code>，把输出填到这里。</p>
          <label>搜索关键词（监控跑偏找回必填）</label>
          <input name="search_keyword" value="__SEARCH_KEYWORD__" placeholder="用于从首页/搜索页找回目标演出">
          <label style="display:flex;align-items:center;gap:8px;cursor:pointer;">
            <input type="checkbox" name="monitor_only" __MONITOR_ONLY__ style="width:auto;">
            监控模式（速度优先：识别页面，详情页极速点击右下角购买区）
          </label>
          <p class="hint">开启后会先识别当前 App 页面；在详情页优先点击底部右侧购买区，未进入下一步再用购买关键词兜底；跑到首页/搜索页时会用搜索关键词尝试找回。</p>
          <div class="row">
            <div>
              <label>设备名称</label>
              <input name="device_name" value="__DEVICE_NAME__" placeholder="设备ID，如 31fa3498">
            </div>
            <div>
              <label>系统版本</label>
              <input name="platform_version" value="__PLATFORM_VERSION__" placeholder="留空自动检测">
            </div>
          </div>
          <div class="row">
            <div>
              <label>票价索引 (price_index)</label>
              <input name="price_index" type="number" value="__PRICE_INDEX__" min="0">
            </div>
            <div>
              <label>最大重试次数</label>
              <input name="max_retries" type="number" value="__MAX_RETRIES__" min="1" max="10">
            </div>
          </div>
        </div>

        <div class="row">
          <div>
            <label>目标城市</label>
            <input name="target_city" value="__TARGET_CITY__" placeholder="可空，例如 杭州">
          </div>
          <div>
            <label>目标场次（一行一个）</label>
            <textarea name="target_dates" placeholder="可空，例如 周六">__TARGET_DATES__</textarea>
          </div>
        </div>
        <div class="row">
          <div>
            <label>目标票档（一行一个）</label>
            <textarea name="target_prices" placeholder="可空，例如 看台580">__TARGET_PRICES__</textarea>
          </div>
          <div>
            <label>提交模式</label>
            <select name="submit_mode">
              <option value="manual_submit" __SUBMIT_MANUAL__>手动提交 (安全)</option>
              <option value="auto_submit" __SUBMIT_AUTO__>自动提交</option>
            </select>
          </div>
        </div>
        <label>观演人姓名</label>
        <textarea name="buyer_names" placeholder="一行一个，可空">__BUYER_NAMES__</textarea>
        <details>
          <summary>高级：关键词兜底配置</summary>
        <label>自定义购买关键词</label>
        <textarea name="custom_buy_keywords" placeholder="一行一个，优先匹配">__CUSTOM_BUY__</textarea>
        <label>默认购买关键词</label>
        <textarea name="buy_keywords">__BUY_KEYWORDS__</textarea>
        <label>提交页关键词</label>
        <textarea name="submit_keywords">__SUBMIT_KEYWORDS__</textarea>
        <label>支付页关键词</label>
        <textarea name="payment_keywords">__PAYMENT_KEYWORDS__</textarea>
        </details>
        <p class="hint">安全边界：默认手动提交模式，脚本停在提交/支付页面前。不处理验证码、滑块或支付。</p>
        <div class="actions">
          <button class="ghost" type="submit">保存配置</button>
        </div>
      </form>
      <div class="actions">
        <form method="post" action="/start"><button class="primary" type="submit">启动脚本</button></form>
        <form method="post" action="/stop"><button class="danger" type="submit">停止脚本</button></form>
        <form method="get" action="/"><button class="ghost" type="submit">刷新日志</button></form>
      </div>
      <p class="hint">提示：切换模式后请先点击「保存配置」再启动脚本。</p>
    </section>
    <section>
      <h3>运行日志</h3>
      <pre id="log-output">__LOGS__</pre>
    </section>
  </main>
  <script>
    function toggleMode() {
      var mode = document.querySelector('input[name="mode"]:checked').value;
      document.getElementById('web-section').style.display = mode === 'web' ? '' : 'none';
      document.getElementById('mobile-section').style.display = mode === 'mobile' ? '' : 'none';
    }
    async function refreshLogs() {
      try {
        var response = await fetch('/logs', { cache: 'no-store' });
        if (!response.ok) return;
        var payload = await response.json();
        var output = document.getElementById('log-output');
        var nearBottom = output.scrollTop + output.clientHeight >= output.scrollHeight - 24;
        output.textContent = (payload.logs || []).join(String.fromCharCode(10));
        if (nearBottom) output.scrollTop = output.scrollHeight;
      } catch (err) {
      }
    }
    toggleMode();
    refreshLogs();
    setInterval(refreshLogs, 1000);
  </script>
</body>
</html>"""
    replacements = {
        "__MODE_CLASS__": mode,
        "__MODE_LABEL__": "Mobile 移动端" if mode == "mobile" else "Web 浏览器",
        "__MODE_WEB_ACTIVE__": "active" if mode == "web" else "",
        "__MODE_MOBILE_ACTIVE__": "active" if mode == "mobile" else "",
        "__STATUS__": esc(status),
        "__MESSAGE__": esc(message),
        "__MODE_WEB__": "checked" if mode == "web" else "",
        "__MODE_MOBILE__": "checked" if mode == "mobile" else "",
        "__DAMAI_SELECTED__": "selected" if config.get("platform") == "damai" else "",
        "__MAOYAN_SELECTED__": "selected" if config.get("platform") == "maoyan" else "",
        "__TARGET_URL__": esc(config.get("target_url")),
        "__USER_DATA_DIR__": esc(config.get("user_data_dir")),
        "__POLL_INTERVAL__": esc(config.get("poll_interval_ms")),
        "__MAX_RUNTIME__": esc(config.get("max_runtime_sec")),
        "__FLOW_AUTO__": "selected" if config.get("flow_mode") == "auto" else "",
        "__FLOW_SELECTOR__": "selected" if config.get("flow_mode") == "selector_only" else "",
        "__FLOW_KEYWORD__": "selected" if config.get("flow_mode") == "keyword_only" else "",
        "__TARGET_DATE__": esc(config.get("target_date")),
        "__TARGET_PRICE__": esc(config.get("target_price")),
        "__TARGET_CITY__": esc(config.get("target_city")),
        "__TARGET_DATES__": esc(textarea_value(config, "target_dates")),
        "__TARGET_PRICES__": esc(textarea_value(config, "target_prices")),
        "__BUYER_NAMES__": esc(textarea_value(config, "buyer_names")),
        "__SUBMIT_MANUAL__": "selected" if config.get("submit_mode", "manual_submit") == "manual_submit" else "",
        "__SUBMIT_AUTO__": "selected" if config.get("submit_mode") == "auto_submit" else "",
        "__CUSTOM_BUY__": esc(textarea_value(config, "custom_buy_keywords")),
        "__BUY_KEYWORDS__": esc(textarea_value(config, "buy_keywords")),
        "__SUBMIT_KEYWORDS__": esc(textarea_value(config, "submit_keywords")),
        "__PAYMENT_KEYWORDS__": esc(textarea_value(config, "payment_keywords")),
        "__APPIUM_URL__": esc(config.get("appium_server_url", "http://127.0.0.1:4723")),
        "__APPIUM_COMMAND__": esc(config.get("appium_command")),
        "__SEARCH_KEYWORD__": esc(config.get("search_keyword")),
        "__MONITOR_ONLY__": "checked" if config.get("monitor_only") else "",
        "__DEVICE_NAME__": esc(config.get("device_name")),
        "__PLATFORM_VERSION__": esc(config.get("platform_version")),
        "__PRICE_INDEX__": esc(config.get("price_index", 0)),
        "__MAX_RETRIES__": esc(config.get("max_retries", 3)),
        "__LOGS__": esc(logs),
    }
    for key, value in replacements.items():
        body = body.replace(key, value)
    return body.encode("utf-8")


class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if urlparse(self.path).path == "/logs":
            payload = {
                "running": RUNNER.is_running(),
                "logs": RUNNER.snapshot(),
            }
            content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return
        self._send_html(render_page())

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8")
        data = {key: values[-1] for key, values in parse_qs(raw).items()}
        path = urlparse(self.path).path

        if path == "/save":
            config = build_config_from_form(data)
            save_dashboard_config(config)
            self._send_html(render_page("配置已保存"))
            return

        if path == "/start":
            config = load_dashboard_config()
            mode = config.get("mode", "web")
            if mode != "mobile" and not config.get("target_url"):
                self._send_html(render_page("请先填写目标页面 URL 并保存"))
                return
            if mode == "mobile" and config.get("monitor_only") and not config.get("search_keyword"):
                self._send_html(render_page("Mobile 监控模式需要填写搜索关键词，用于页面跑偏时找回目标演出"))
                return
            if RUNNER.is_running():
                self._send_html(render_page("脚本已在运行中（{} 模式），请先停止再启动".format(RUNNER.running_mode or "未知")))
                return
            save_dashboard_config(config)
            ok, message = RUNNER.start(LOCAL_CONFIG)
            self._send_html(render_page(message))
            return

        if path == "/stop":
            ok, message = RUNNER.stop()
            self._send_html(render_page(message))
            return

        self.send_error(404)

    def log_message(self, format, *args):
        return

    def _send_html(self, content):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def serve(host="127.0.0.1", port=8765, open_browser=True):
    server = ThreadingHTTPServer((host, port), DashboardHandler)
    url = "http://{}:{}/".format(host, port)
    print("Dashboard: {}".format(url))
    if open_browser:
        webbrowser.open(url)
    server.serve_forever()


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Ticket helper dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    serve(args.host, args.port, open_browser=not args.no_open)


if __name__ == "__main__":
    main()
