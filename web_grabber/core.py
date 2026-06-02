import json
import re
from pathlib import Path


DEFAULT_CONFIG = {
    "mode": "web",
    "platform": "damai",
    "target_url": "",
    "user_data_dir": ".browser-profile",
    "headless": False,
    "poll_interval_ms": 120,
    "max_runtime_sec": 600,
    "stop_before_submit": True,
    "auto_submit": False,
    "submit_mode": "manual_submit",
    "flow_mode": "auto",
    "target_date": "",
    "target_price": "",
    "target_city": "",
    "target_dates": [],
    "target_prices": [],
    "ticket_count": 1,
    "buyer_names": [],
    "custom_buy_keywords": [],
    "buy_keywords": [
        "立即购买",
        "立即购票",
        "选座购买",
        "特惠选座",
        "选座",
        "购买",
        "抢购",
        "预订",
    ],
    "submit_keywords": [
        "提交订单",
        "确认订单",
        "确认提交",
        "去支付",
    ],
    "payment_keywords": [
        "收银台",
        "支付",
        "付款",
    ],
    "buyer_keywords": [],
    # Mobile/Appium specific
    "appium_server_url": "http://127.0.0.1:4723",
    "appium_command": "",
    "search_keyword": "",
    "monitor_only": False,
    "price_index": 0,
    "device_name": "",
    "platform_version": "",
    "max_retries": 3,
}

FLOW_MODES = {"auto", "keyword_only", "selector_only"}
SUBMIT_MODES = {"manual_submit", "auto_submit"}


def normalize_flow_mode(value):
    return value if value in FLOW_MODES else "auto"


def normalize_text_list(value):
    if isinstance(value, list):
        return value
    items = []
    for line in (value or "").replace(",", "\n").splitlines():
        item = line.strip()
        if item:
            items.append(item)
    return items


def mask_name(name):
    if not name:
        return ""
    length = len(name)
    if length == 1:
        return "*"
    if length == 2:
        return name[0] + "*"
    return name[0] + "*" * (length - 2) + name[-1]


def merge_config(overrides):
    config = dict(DEFAULT_CONFIG)
    for key, value in (overrides or {}).items():
        config[key] = value

    config["stop_before_submit"] = bool(config.get("stop_before_submit", True))
    config["auto_submit"] = bool(config.get("auto_submit", False))
    config["flow_mode"] = normalize_flow_mode(config.get("flow_mode"))
    config["buyer_names"] = list(config.get("buyer_names") or [])
    config["target_dates"] = normalize_text_list(config.get("target_dates"))
    config["target_prices"] = normalize_text_list(config.get("target_prices"))
    config["target_city"] = config.get("target_city", "")

    submit_mode = config.get("submit_mode", "manual_submit")
    if submit_mode not in SUBMIT_MODES:
        submit_mode = "manual_submit"
    config["submit_mode"] = submit_mode

    if submit_mode == "manual_submit":
        config["auto_submit"] = False
        config["stop_before_submit"] = True
    elif submit_mode == "auto_submit":
        if config.get("auto_submit"):
            config["stop_before_submit"] = False
        else:
            config["auto_submit"] = False
            config["stop_before_submit"] = True

    raw_count = config.get("ticket_count")
    if raw_count is None or raw_count == "":
        config["ticket_count"] = max(len(config["buyer_names"]), 1)
    else:
        config["ticket_count"] = max(int(raw_count), 1)

    return config


def load_config(path):
    config_path = Path(path)
    data = json.loads(config_path.read_text(encoding="utf-8"))
    config = merge_config(data)
    if config.get("mode") != "mobile" and not config["target_url"]:
        raise ValueError("target_url is required in web config")
    return config


def compact_text(value):
    return re.sub(r"\s+", "", value or "")


def find_first_keyword(text, custom_keywords=None, default_keywords=None):
    haystack = compact_text(text)
    for keyword in list(custom_keywords or []) + list(default_keywords or []):
        if keyword and compact_text(keyword) in haystack:
            return keyword
    return None


def is_submit_like(text, config):
    return (
        find_first_keyword(text, default_keywords=config.get("submit_keywords")) is not None
        or find_first_keyword(text, default_keywords=config.get("payment_keywords")) is not None
    )
