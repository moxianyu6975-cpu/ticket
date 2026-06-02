import argparse
import os
import shutil
import subprocess
import time
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from ..core import load_config, mask_name
from .common import FlowResult


@dataclass
class PageSignal:
    state: str
    reason: str
    candidates: list
    summary: str


def _find_adb():
    """Find adb executable path, trying common locations."""
    # 1. Check PATH
    adb_in_path = shutil.which("adb")
    if adb_in_path:
        return adb_in_path
    # 2. Check ANDROID_HOME
    android_home = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if android_home:
        candidate = os.path.join(android_home, "platform-tools", "adb.exe")
        if os.path.isfile(candidate):
            return candidate
    # 3. Common Windows locations
    for base in [
        os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk"),
        r"D:\platform-tools-latest-windows",
        r"C:\platform-tools-latest-windows",
    ]:
        candidate = os.path.join(base, "platform-tools", "adb.exe")
        if os.path.isfile(candidate):
            return candidate
    return None


def _ensure_android_home():
    """Set ANDROID_HOME in os.environ if not already set."""
    if os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT"):
        return
    adb_path = _find_adb()
    if adb_path:
        # adb is at <ANDROID_HOME>/platform-tools/adb.exe
        android_home = os.path.dirname(os.path.dirname(adb_path))
        os.environ["ANDROID_HOME"] = android_home
        os.environ["ANDROID_SDK_ROOT"] = android_home


def _is_appium_running(server_url="http://127.0.0.1:4723"):
    """Check if Appium server is reachable. Uses fast socket probe first."""
    parsed = urlparse(server_url)
    host = parsed.hostname or "127.0.0.1"
    port = str(parsed.port or 4723)
    if not _port_in_use(host, port):
        return False
    try:
        req = urllib.request.Request(server_url + "/status", method="GET")
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.status == 200
    except Exception:
        return False


def _port_in_use(host, port):
    """Fast socket connect probe (~100ms) to check if port is occupied."""
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.1)
    try:
        return sock.connect_ex((host, int(port))) == 0
    except Exception:
        return False
    finally:
        sock.close()


def _kill_process_on_port(port):
    """Kill processes listening on the given port (Windows)."""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-NetTCPConnection -LocalPort {} -State Listen -ErrorAction SilentlyContinue).OwningProcess".format(port)],
            capture_output=True, text=True, timeout=5,
        )
        for pid_str in result.stdout.strip().split():
            pid = pid_str.strip()
            if pid.isdigit():
                print("[INFO] Killing stale process on port {}: PID {}".format(port, pid), flush=True)
                subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, timeout=5)
    except Exception:
        pass


def _command_for_appium_path(path):
    if not path:
        return None
    path = path.strip().strip('"')
    if path == "(Get-Command appium).Source":
        return ["powershell-expression", "(Get-Command appium).Source"]
    if path.lower().endswith(".ps1"):
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path]
    return [path]


def _candidate_appium_commands(config=None):
    commands = []
    configured = (config or {}).get("appium_command")
    configured_command = _command_for_appium_path(configured)
    if configured_command:
        commands.append(configured_command)
    for name in ["appium", "appium.cmd"]:
        found = shutil.which(name)
        if found:
            commands.append([found])
    commands.append(["appium"])

    for env_name in ["APPDATA", "LOCALAPPDATA"]:
        base = os.environ.get(env_name)
        if not base:
            continue
        candidates = [
            os.path.join(base, "npm", "appium.cmd"),
            os.path.join(base, "npm", "appium"),
        ]
        for candidate in candidates:
            commands.append([candidate])

    seen = set()
    unique = []
    for command in commands:
        key = tuple(command)
        if key in seen:
            continue
        seen.add(key)
        unique.append(command)
    return unique


def _format_appium_candidates(config=None):
    return ", ".join(" ".join(command) for command in _candidate_appium_commands(config=config))


def _popen_command_for_appium(appium_cmd, host, port):
    if appium_cmd[0] == "powershell-expression":
        command_text = "& {} --address {} --port {}".format(appium_cmd[1], host, port)
        return [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            command_text,
        ]

    exe = appium_cmd[0]
    args = appium_cmd + ["--address", host, "--port", port]
    if exe.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c"] + args
    return args


def _start_appium(server_url="http://127.0.0.1:4723", config=None):
    """Start Appium server with ANDROID_HOME set. Returns subprocess.Popen or None."""
    _ensure_android_home()
    android_home = os.environ.get("ANDROID_HOME", "")
    env = dict(os.environ)
    if android_home:
        env["ANDROID_HOME"] = android_home
        env["ANDROID_SDK_ROOT"] = android_home

    parsed = urlparse(server_url)
    host = parsed.hostname or "127.0.0.1"
    port = str(parsed.port or 4723)

    # Clean up stale process occupying the port (only if port is occupied AND not responding)
    if _port_in_use(host, port) and not _is_appium_running(server_url):
        print("[WARN] Port {} occupied but Appium not responding, cleaning up...".format(port), flush=True)
        _kill_process_on_port(port)
        time.sleep(1)

    for appium_cmd in _candidate_appium_commands(config=config):
        popen_cmd = _popen_command_for_appium(appium_cmd, host, port)
        exe = appium_cmd[0]
        if exe not in {"appium", "powershell", "powershell-expression"} and not os.path.exists(exe):
            print("[DEBUG] Skipping {} (not found)".format(exe), flush=True)
            continue
        print("[DEBUG] Trying: {}".format(" ".join(popen_cmd)), flush=True)
        try:
            proc = subprocess.Popen(
                popen_cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
            )
        except FileNotFoundError:
            print("[DEBUG] FileNotFoundError", flush=True)
            continue
        except Exception as e:
            print("[DEBUG] Popen error: {}".format(e), flush=True)
            continue

        for i in range(15):
            time.sleep(1)
            try:
                if _is_appium_running(server_url):
                    print("[DEBUG] Appium ready after {}s".format(i + 1), flush=True)
                    return proc
                if proc.poll() is not None:
                    print("[DEBUG] Process exited with code {}".format(proc.returncode), flush=True)
                    break
            except Exception as e:
                print("[DEBUG] Health check error: {}".format(e), flush=True)
                break
        try:
            proc.terminate()
        except Exception:
            pass

    # Do NOT kill processes on the port here — another instance may have
    # successfully started it (e.g. the dashboard). Only clean up in the
    # pre-loop check above.
    return None


class DamaiMobileBot:
    def __init__(self, config):
        self.config = config
        self.driver = None
        self.wait = None

    def _cleanup_stale_uiautomator2(self):
        """Kill stale UiAutomator2 server processes on the device from previous unclosed sessions."""
        try:
            subprocess.run(
                ["adb", "-s", self.config.get("device_name", ""),
                 "shell", "am", "force-stop", "io.appium.uiautomator2.server"],
                capture_output=True, timeout=5,
            )
            subprocess.run(
                ["adb", "-s", self.config.get("device_name", ""),
                 "shell", "am", "force-stop", "io.appium.uiautomator2.server.test"],
                capture_output=True, timeout=5,
            )
            subprocess.run(
                ["adb", "forward", "--remove-all"],
                capture_output=True, timeout=5,
            )
        except Exception:
            pass

    def _setup_driver(self):
        try:
            from appium import webdriver
            from appium.options.common.base import AppiumOptions
            from appium.webdriver.client_config import AppiumClientConfig
        except ImportError:
            raise RuntimeError(
                "appium-python-client not installed. "
                "Run: pip install Appium-Python-Client"
            )

        # Clean up stale UiAutomator2 server on device from previous unclosed sessions
        self._cleanup_stale_uiautomator2()

        capabilities = {
            "platformName": "Android",
            "platformVersion": self.config.get("platform_version") or "16",
            "deviceName": self.config.get("device_name") or "emulator-5554",
            "appPackage": "cn.damai",
            "appActivity": ".launcher.splash.SplashMainActivity",
            "noReset": True,
            "newCommandTimeout": 6000,
            "automationName": "UiAutomator2",
            "skipServerInstallation": True,
            "skipDeviceInitialization": True,
            "ignoreHiddenApiPolicyError": True,
            "disableWindowAnimation": True,
            "shouldTerminateApp": False,
            "adbExecTimeout": 20000,
            "uiautomator2ServerInstallTimeout": 20000,
        }

        options = AppiumOptions()
        options.load_capabilities(capabilities)
        server_url = self.config.get("appium_server_url", "http://127.0.0.1:4723")
        print("[INFO] Connecting to Appium at {}...".format(server_url), flush=True)
        client_config = AppiumClientConfig(remote_server_addr=server_url, timeout=120)
        self.driver = webdriver.Remote(command_executor=server_url, options=options, client_config=client_config)
        print("[INFO] Appium session created", flush=True)

        self.driver.update_settings({
            "waitForIdleTimeout": 0,
            "actionAcknowledgmentTimeout": 0,
            "keyInjectionDelay": 0,
            "waitForSelectorTimeout": 300,
            "ignoreUnimportantViews": False,
            "allowInvisibleElements": True,
            "enableNotificationListener": False,
        })

        from selenium.webdriver.support.ui import WebDriverWait
        self.wait = WebDriverWait(self.driver, 2)

    def _teardown_driver(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None

    def ultra_fast_click(self, by, value, timeout=1.5):
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.common.exceptions import TimeoutException

        try:
            el = WebDriverWait(self.driver, timeout).until(
                EC.presence_of_element_located((by, value))
            )
            rect = el.rect
            x = rect['x'] + rect['width'] // 2
            y = rect['y'] + rect['height'] // 2
            self.driver.execute_script("mobile: clickGesture", {
                "x": x, "y": y, "duration": 50
            })
            return True
        except TimeoutException:
            return False

    def ultra_batch_click(self, elements_info, timeout=2):
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.common.exceptions import TimeoutException

        coordinates = []
        for by, value in elements_info:
            try:
                el = WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((by, value))
                )
                rect = el.rect
                x = rect['x'] + rect['width'] // 2
                y = rect['y'] + rect['height'] // 2
                coordinates.append((x, y, value))
            except TimeoutException:
                print("[WARN] Timeout finding element: {}".format(value), flush=True)
            except Exception as e:
                print("[WARN] Error finding element {}: {}".format(value, e), flush=True)

        print("[INFO] Found {}/{} elements".format(len(coordinates), len(elements_info)), flush=True)
        for i, (x, y, value) in enumerate(coordinates):
            self.driver.execute_script("mobile: clickGesture", {
                "x": x, "y": y, "duration": 30
            })
            if i < len(coordinates) - 1:
                time.sleep(0.01)
            print("[CLICK] {}".format(value), flush=True)
        return len(coordinates)

    def smart_wait_and_click(self, by, value, backup_selectors=None, timeout=1.5):
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.common.exceptions import TimeoutException

        selectors = [(by, value)]
        if backup_selectors:
            selectors.extend(backup_selectors)

        for sel_by, sel_value in selectors:
            try:
                el = WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((sel_by, sel_value))
                )
                rect = el.rect
                x = rect['x'] + rect['width'] // 2
                y = rect['y'] + rect['height'] // 2
                self.driver.execute_script("mobile: clickGesture", {
                    "x": x, "y": y, "duration": 50
                })
                return True
            except TimeoutException:
                continue
        return False

    def _page_text(self):
        try:
            return self.driver.page_source or ""
        except Exception:
            return ""

    def _has_any_text(self, text, keywords):
        compact = (text or "").replace(" ", "")
        return any(keyword in compact for keyword in keywords)

    def _page_nodes(self):
        source = self._page_text()
        nodes = []
        try:
            root = ET.fromstring(source)
            iterable = root.iter()
        except Exception:
            return nodes

        for node in iterable:
            attrs = dict(node.attrib)
            text = attrs.get("text") or ""
            desc = attrs.get("content-desc") or attrs.get("contentDescription") or ""
            resource_id = attrs.get("resource-id") or attrs.get("resourceId") or ""
            class_name = attrs.get("class") or attrs.get("className") or ""
            clickable = attrs.get("clickable") or ""
            visible_bits = [value for value in [text, desc, resource_id, class_name] if value]
            if visible_bits:
                nodes.append({
                    "text": text,
                    "content-desc": desc,
                    "resource-id": resource_id,
                    "class": class_name,
                    "clickable": clickable,
                    "haystack": " ".join(visible_bits),
                })
        return nodes

    def _page_haystack(self):
        text = self._page_text()
        node_bits = [node["haystack"] for node in self._page_nodes()]
        return " ".join([text] + node_bits)

    def _diagnostic_summary(self, limit=8):
        nodes = self._page_nodes()
        if not nodes:
            text = self._page_text().replace("\n", " ").strip()
            return text[:500] if text else "(empty page_source)"

        parts = []
        for node in nodes[:limit]:
            fields = []
            for key in ["text", "content-desc", "resource-id", "class", "clickable"]:
                value = node.get(key)
                if value:
                    fields.append("{}={}".format(key, value))
            if fields:
                parts.append("[{}]".format(", ".join(fields)))
        return " ".join(parts) or "(no useful node attributes)"

    def _match_signal(self, haystack, nodes, keywords, state):
        for keyword in keywords:
            if keyword and keyword in haystack:
                attr_name = "page_source"
                for node in nodes:
                    for key in ["text", "content-desc", "resource-id", "class"]:
                        if keyword in (node.get(key) or ""):
                            attr_name = key
                            break
                    if attr_name != "page_source":
                        break
                candidates = [
                    node.get("text") or node.get("content-desc") or node.get("resource-id")
                    for node in nodes
                    if keyword in node.get("haystack", "")
                ]
                return PageSignal(
                    state,
                    "matched {}: {}".format(attr_name, keyword),
                    [value for value in candidates if value][:5],
                    self._diagnostic_summary(),
                )
        return None

    def inspect_page_state(self):
        haystack = self._page_haystack()
        nodes = self._page_nodes()
        checks = [
            ("blocked", ["登录", "验证码", "滑块", "验证", "安全验证"]),
            # Detail pages MUST be checked before buyer — the detail page
            # info section contains "观演人"/"实名" which would otherwise
            # trigger a false "buyer" classification.
            ("detail_reserved", ["预约抢票", "已预约", "预约中"]),
            ("detail", ["项目详情", "演出详情", "立即购买", "立即抢购", "选座购买", "抢购", "想看", "开售", "时间", "场馆", "trade_project_detail_purchase_status_bar_container_fl"]),
            ("buyer", ["立即提交", "提交订单", "确认订单", "收货地址", "选择观演人", "已选"]),
            ("sku", ["请选择票档", "票档", "数量", "确定", "确认购买", "btn_buy_view", "价格", "张"]),
            ("search_results", ["搜索结果", "综合排序", "相关演出", "全部演出"]),
            ("home", ["首页", "搜索", "推荐", "我的"]),
        ]
        for state, keywords in checks:
            signal = self._match_signal(haystack, nodes, keywords, state)
            if signal:
                return signal
        return PageSignal("unknown", "no known page markers matched", [], self._diagnostic_summary())

    def detect_page_state(self):
        return self.inspect_page_state().state

    def _dump_page_source_if_enabled(self, signal, log=print):
        if not self.config.get("debug_page_dump"):
            return
        try:
            dump_dir = Path(self.config.get("debug_page_dump_dir") or "debug")
            dump_dir.mkdir(parents=True, exist_ok=True)
            path = dump_dir / "mobile_page_source_{}.xml".format(int(time.time() * 1000))
            path.write_text(self._page_text(), encoding="utf-8")
            log("[DEBUG] 已写入页面 XML: {} ({})".format(path, signal.state))
        except Exception as e:
            log("[DEBUG] 页面 XML 写入失败: {}".format(e))

    def _click_element_center(self, el, duration=30):
        rect = el.rect
        x = rect["x"] + rect["width"] // 2
        y = rect["y"] + rect["height"] // 2
        self.driver.execute_script("mobile: clickGesture", {
            "x": x,
            "y": y,
            "duration": duration,
        })
        return x, y

    def _click_bottom_right_cta(self, log=print):
        size = self.driver.get_window_size()
        x = int(size["width"] * 0.78)
        y = int(size["height"] * 0.94)
        self.driver.execute_script("mobile: clickGesture", {
            "x": x,
            "y": y,
            "duration": 25,
        })
        log("[MONITOR] 已极速点击底部右侧购买区 ({}, {})".format(x, y))

    def _find_clickable_self_or_parent(self, el, max_depth=2):
        current = el
        for _ in range(max_depth + 1):
            try:
                if str(current.get_attribute("clickable")).lower() == "true":
                    return current
            except Exception:
                pass
            try:
                current = current.find_element("xpath", "..")
            except Exception:
                break
        return None

    def _advanced_after_buy_click(self):
        return self.detect_page_state() in {"sku", "buyer"}

    def try_keyword_buy_click(self, log=print):
        try:
            from appium.webdriver.common.appiumby import AppiumBy
        except ImportError:
            AppiumBy = None

        buy_keywords = ["立即购买", "立即抢购", "选座购买", "抢购", "购买"]
        blocked_keywords = ["预约", "售罄", "缺货", "无票", "不可购买"]
        last_candidates = []

        for keyword in buy_keywords:
            if AppiumBy:
                elements = self.driver.find_elements(
                    AppiumBy.ANDROID_UIAUTOMATOR,
                    'new UiSelector().textContains("{}")'.format(keyword),
                )
            else:
                elements = self.driver.find_elements(None, keyword)

            for el in elements:
                text = (getattr(el, "text", "") or "").strip()
                if text:
                    last_candidates.append(text)
                if not text or any(bad in text for bad in blocked_keywords):
                    continue
                if not any(good in text for good in buy_keywords):
                    continue

                target = self._find_clickable_self_or_parent(el)
                if target is None:
                    target = el
                    log("[MONITOR] 购买文案「{}」未找到可点击父级，退回点文本中心".format(text))
                x, y = self._click_element_center(target, duration=25)
                log("[MONITOR] 已点击购买文案「{}」附近 ({}, {})".format(text, x, y))
                return True

        if last_candidates:
            log("[MONITOR] 看到候选文案但不可点击或不可售: {}".format(" / ".join(last_candidates[:5])))
        return False

    def _type_text(self, el, text):
        if hasattr(self.driver, "typed"):
            self.driver.typed.append(text)
            return
        try:
            el.send_keys(text)
        except Exception:
            try:
                self.driver.execute_script("mobile: type", {"text": text})
            except Exception:
                pass

    def _submit_search(self):
        try:
            self.driver.press_keycode(66)
            return True
        except Exception:
            pass
        try:
            self.driver.execute_script("mobile: pressKey", {"keycode": 66})
            return True
        except Exception:
            return False

    def _close_common_popups(self, log=print):
        try:
            from appium.webdriver.common.appiumby import AppiumBy
        except ImportError:
            AppiumBy = None
        if not AppiumBy:
            return False

        close_texts = ["关闭", "知道了", "稍后再说", "暂不", "取消"]
        for text in close_texts:
            try:
                elements = self.driver.find_elements(
                    AppiumBy.ANDROID_UIAUTOMATOR,
                    'new UiSelector().textContains("{}")'.format(text),
                )
                for el in elements:
                    target = self._find_clickable_self_or_parent(el) or el
                    self._click_element_center(target)
                    log("[RECOVER] 已尝试关闭弹窗: {}".format(text))
                    return True
            except Exception:
                continue
        return False

    def recover_to_detail_page(self, log=print):
        state = self.detect_page_state()
        if state in {"detail", "sku", "buyer"}:
            return True
        if state in {"blocked", "unknown"}:
            log("[RECOVER] 当前页面状态为 {}，不自动盲点，请手动处理".format(state))
            return False

        keyword = (self.config.get("search_keyword") or "").strip()
        if not keyword:
            log("[RECOVER] 找回页面需要 search_keyword，请先在 dashboard 填写搜索关键词")
            return False

        self._close_common_popups(log=log)

        try:
            from appium.webdriver.common.appiumby import AppiumBy
            search_boxes = self.driver.find_elements(
                AppiumBy.ANDROID_UIAUTOMATOR,
                'new UiSelector().textContains("搜索")',
            )
        except ImportError:
            search_boxes = self.driver.find_elements(None, "搜索")
        except Exception:
            search_boxes = []

        for el in search_boxes:
            try:
                target = self._find_clickable_self_or_parent(el) or el
                self._click_element_center(target)
                self._type_text(el, keyword)
                self._submit_search()
                time.sleep(0.2)
                log("[RECOVER] 已输入搜索关键词: {}".format(keyword))
                break
            except Exception:
                continue

        try:
            from appium.webdriver.common.appiumby import AppiumBy
            candidates = self.driver.find_elements(
                AppiumBy.ANDROID_UIAUTOMATOR,
                'new UiSelector().textContains("{}")'.format(keyword),
            )
        except Exception:
            try:
                candidates = self.driver.find_elements(None, keyword)
            except Exception:
                candidates = []
        for el in candidates:
            text = getattr(el, "text", "") or ""
            if keyword in text:
                target = self._find_clickable_self_or_parent(el) or el
                self._click_element_center(target)
                time.sleep(0.2)
                if self.detect_page_state() == "detail":
                    log("[RECOVER] 已找回目标详情页")
                    return True

        if self.detect_page_state() == "detail":
            return True
        log("[RECOVER] 未能通过搜索关键词找回目标详情页")
        return False

    def monitor_buy_entry(self, log=print):
        start_time = time.time()
        max_wait = self.config.get("max_runtime_sec", 600)
        poll_interval = self.config.get("poll_interval_ms", 120) / 1000.0
        last_debug_state = None

        log("[MONITOR] 速度优先监控：识别当前页面，详情页优先点底部右侧购买区")
        while time.time() - start_time < max_wait:
            signal = self.inspect_page_state()
            state = signal.state
            candidate_text = " / ".join(signal.candidates) if signal.candidates else "无"
            log("[MONITOR] 当前页面状态: {} | 依据: {} | 候选: {}".format(
                state, signal.reason, candidate_text
            ))

            if state in {"sku", "buyer"}:
                return True
            if state in {"home", "search_results"}:
                if not self.recover_to_detail_page(log=log):
                    return False
                continue
            if state in {"blocked", "unknown"}:
                if state != last_debug_state:
                    log("[MONITOR] 页面摘要: {}".format(signal.summary))
                    self._dump_page_source_if_enabled(signal, log=log)
                    last_debug_state = state
                log("[MONITOR] 当前页面不适合自动点击，请手动切回目标详情页")
                return False
            if state not in {"detail", "detail_reserved"}:
                time.sleep(poll_interval)
                continue

            if state == "detail_reserved":
                log("[MONITOR] 已在详情页预约阶段，等待购买入口；只做右下角快速探测，不点击购买文案兜底")

            self._click_bottom_right_cta(log=log)
            time.sleep(0.15)
            if self._advanced_after_buy_click():
                log("[MONITOR] 底部右侧点击后已进入下一步")
                return True

            if state == "detail_reserved":
                time.sleep(poll_interval)
                continue

            if self.try_keyword_buy_click(log=log):
                time.sleep(0.15)
                if self._advanced_after_buy_click():
                    log("[MONITOR] 关键词兜底点击后已进入下一步")
                    return True
                log("[MONITOR] 点击后未进入票档/观演人页，继续监控")

            time.sleep(poll_interval)

        log("[MONITOR] 等待超时 ({}s)，未进入购买下一步".format(max_wait))
        return False

    def _select_price(self, price_index, log=print):
        from appium.webdriver.common.appiumby import AppiumBy
        from selenium.webdriver.common.by import By

        log("[FLOW] Selecting price (index={})...".format(price_index))
        try:
            price_container = self.driver.find_element(
                By.ID, 'cn.damai:id/project_detail_perform_price_flowlayout'
            )
            target_price = price_container.find_element(
                AppiumBy.ANDROID_UIAUTOMATOR,
                'new UiSelector().className("android.widget.FrameLayout").index({}).clickable(true)'.format(price_index)
            )
            self.driver.execute_script('mobile: clickGesture', {'elementId': target_price.id})
            return True
        except Exception as e:
            log("[ERROR] Price selection failed: {}".format(e))
            return False

    def _select_quantity(self, ticket_count, log=print):
        from selenium.webdriver.common.by import By

        clicks_needed = ticket_count - 1
        if clicks_needed <= 0:
            return True
        log("[FLOW] Selecting quantity (+{})...".format(clicks_needed))
        try:
            if not self.driver.find_elements(by=By.ID, value='layout_num'):
                log("[ERROR] Quantity selector not found")
                return False
            plus_button = self.driver.find_element(By.ID, 'img_jia')
            for _ in range(clicks_needed):
                self._click_element_center(plus_button, duration=50)
                time.sleep(0.02)
            return True
        except Exception as e:
            log("[ERROR] Quantity selection failed: {}".format(e))
            return False

    def _confirm_purchase(self, log=print):
        from appium.webdriver.common.appiumby import AppiumBy
        from selenium.webdriver.common.by import By

        log("[FLOW] Confirming purchase...")
        if self.ultra_fast_click(By.ID, "btn_buy_view"):
            return True
        if self.ultra_fast_click(
            AppiumBy.ANDROID_UIAUTOMATOR,
            'new UiSelector().textMatches(".*确定.*|.*购买.*")'
        ):
            return True
        log("[ERROR] Confirm purchase button not found")
        return False

    def _select_buyers(self, buyer_names, ticket_count, log=print):
        from appium.webdriver.common.appiumby import AppiumBy

        selected_names = buyer_names[:ticket_count]
        if not selected_names:
            log("[ERROR] No buyer_names configured")
            return False
        log("[FLOW] Selecting {} buyer(s)...".format(len(selected_names)))
        user_clicks = [
            (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().text("{}")'.format(name))
            for name in selected_names
        ]
        clicked = self.ultra_batch_click(user_clicks)
        if clicked != len(selected_names):
            log("[ERROR] Buyer selection incomplete ({}/{})".format(clicked, len(selected_names)))
            return False
        for name in selected_names:
            log("[FLOW] Selected buyer: {}".format(mask_name(name)))
        return True

    def run_ticket_grabbing(self, log=print):
        from appium.webdriver.common.appiumby import AppiumBy
        from selenium.webdriver.common.by import By

        monitor_only = self.config.get("monitor_only", False)
        log("[INFO] run_ticket_grabbing started (monitor_only={})".format(monitor_only))

        city = self.config.get("target_city", "")
        price_index = self.config.get("price_index", 0)
        buyer_names = self.config.get("buyer_names", [])
        ticket_count = self.config.get("ticket_count", max(len(buyer_names), 1))
        stop_before_submit = self.config.get("stop_before_submit", True)
        monitor_only = self.config.get("monitor_only", False)

        start_time = time.time()

        if monitor_only:
            if not self.monitor_buy_entry(log=log):
                return False

        else:
            # Full flow mode
            # 1. City selection
            if city:
                log("[FLOW] Selecting city: {}".format(city))
                city_selectors = [
                    (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().text("{}")'.format(city)),
                    (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().textContains("{}")'.format(city)),
                    (By.XPATH, '//*[@text="{}"]'.format(city)),
                ]
                if not self.smart_wait_and_click(*city_selectors[0], city_selectors[1:]):
                    log("[WARN] City selection failed")
                    return False

            # 2. Book/reserve button
            log("[FLOW] Clicking book/reserve button...")
            book_selectors = [
                (By.ID, "cn.damai:id/trade_project_detail_purchase_status_bar_container_fl"),
                (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().textMatches(".*预约.*|.*购买.*|.*立即.*")'),
                (By.XPATH, '//*[contains(@text,"预约") or contains(@text,"购买")]'),
            ]
            if not self.smart_wait_and_click(*book_selectors[0], book_selectors[1:]):
                log("[ERROR] Book button click failed")
                return False

        # 3. Price selection (index-based, as Damai app hides price text)
        state = self.detect_page_state()
        if state != "buyer" and not self._select_price(price_index, log=log):
            return False

        # 4. Quantity selection
        if not self._select_quantity(ticket_count, log=log):
            return False

        # 5. Confirm purchase
        state = self.detect_page_state()
        if state != "buyer" and not self._confirm_purchase(log=log):
            return False

        # 6. Select buyers
        if self.detect_page_state() == "buyer" and not self._select_buyers(buyer_names, ticket_count, log=log):
            return False

        # 7. Safety boundary — stop before submit
        if stop_before_submit:
            elapsed = time.time() - start_time
            log("[STOP] Safety boundary: stopping before submit ({:.2f}s)".format(elapsed))
            log("[STOP] Please tap submit manually in the app.")
            return True

        # 8. Submit order (only when auto_submit is explicitly enabled)
        if self.config.get("auto_submit"):
            log("[FLOW] Submitting order...")
            submit_selectors = [
                (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().text("立即提交")'),
                (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().textMatches(".*提交.*|.*确认.*")'),
                (By.XPATH, '//*[contains(@text,"提交")]'),
            ]
            self.smart_wait_and_click(*submit_selectors[0], submit_selectors[1:])

        elapsed = time.time() - start_time
        log("[FLOW] Ticket grabbing flow completed in {:.2f}s".format(elapsed))
        return True

    def run_with_retry(self, log=print):
        max_retries = self.config.get("max_retries", 3)
        for attempt in range(max_retries):
            log("[INFO] Attempt {}/{}...".format(attempt + 1, max_retries))
            try:
                self._setup_driver()
                if self.run_ticket_grabbing(log=log):
                    log("[INFO] Ticket grabbing succeeded!")
                    return FlowResult(True, "success", "抢票流程完成")
            except Exception as e:
                log("[ERROR] Attempt {} failed: {}".format(attempt + 1, e))
            finally:
                self._teardown_driver()

            if attempt < max_retries - 1:
                log("[INFO] Retrying in 2s...")
                time.sleep(2)

        log("[ERROR] All {} attempts failed".format(max_retries))
        return FlowResult(False, "all_retries_failed", "所有重试均失败")


def run(config, log=print):
    bot = DamaiMobileBot(config)
    return bot.run_with_retry(log=log)


def main():
    parser = argparse.ArgumentParser(description="Mobile Damai ticket grabbing")
    parser.add_argument(
        "--config",
        default="config/mobile_damai.example.json",
        help="Path to mobile config JSON",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    server_url = config.get("appium_server_url", "http://127.0.0.1:4723")

    # Auto-start Appium if not running
    appium_proc = None
    if not _is_appium_running(server_url):
        print("[INFO] Appium not running, starting with ANDROID_HOME...", flush=True)
        appium_proc = _start_appium(server_url, config=config)
        if appium_proc:
            print("[INFO] Appium started successfully", flush=True)
        else:
            print("[ERROR] Failed to start Appium. Please start manually:", flush=True)
            print("[ERROR] Appium candidates tried: {}".format(_format_appium_candidates(config=config)), flush=True)
            print("  Run: start_appium.bat", flush=True)
            print("  Or install/fix Appium: npm install -g appium", flush=True)
            print("  Then install driver: appium driver install uiautomator2", flush=True)
            print("  Current device check: adb devices", flush=True)
            return

    _ensure_android_home()

    print("[INFO] Mobile Damai ticket grabber", flush=True)
    print("[INFO] Appium server: {}".format(server_url), flush=True)
    print("[INFO] Target city: {}".format(config.get("target_city")), flush=True)
    print("[INFO] Buyers: {}".format(
        ", ".join(mask_name(n) for n in config.get("buyer_names", []))
    ), flush=True)

    bot = DamaiMobileBot(config)
    try:
        result = bot.run_with_retry()
        print("[RESULT] {}: {}".format(result.reason, result.message), flush=True)
    finally:
        if appium_proc:
            appium_proc.terminate()
            print("[INFO] Appium server stopped", flush=True)


if __name__ == "__main__":
    main()
