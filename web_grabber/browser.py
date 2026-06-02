import asyncio
import time
from pathlib import Path

from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

from .core import find_first_keyword, is_submit_like, load_config
from .platform_flows.common import FlowResult, page_state_from_text, should_fallback_to_keywords
from .platform_flows import damai, maoyan


async def wait_for_manual_close():
    loop = asyncio.get_running_loop()
    print("[INFO] Press Enter in this terminal when you want to close the browser.")
    await loop.run_in_executor(None, input)


async def visible_text(page):
    try:
        return await page.locator("body").inner_text(timeout=1000)
    except PlaywrightTimeoutError:
        return ""


async def click_keyword(page, keyword):
    selectors = [
        page.get_by_role("button", name=keyword),
        page.get_by_text(keyword, exact=False),
    ]

    for locator in selectors:
        try:
            target = locator.first
            if await target.count() == 0:
                continue
            await target.click(timeout=800)
            return True
        except PlaywrightTimeoutError:
            continue
        except Exception:
            continue

    return False


def get_flow(platform):
    if platform == "maoyan":
        return maoyan.run
    return damai.run


async def keyword_loop(page, config, deadline):
    poll_interval = max(int(config["poll_interval_ms"]), 50) / 1000
    click_count = 0
    while time.time() < deadline:
        text = await visible_text(page)
        state = page_state_from_text(text)
        if state in {"submit_page", "payment_page"} or is_submit_like(text, config):
            print("[STOP] Submit/payment-like page detected. Please verify and continue manually.")
            return FlowResult(True, state, "确认/支付页面停止")
        if state in {"unsupported_web_purchase", "captcha_or_verify", "login_required"}:
            print("[STOP] Page state: {}".format(state))
            return FlowResult(False, state, "页面状态阻止继续")

        keyword = find_first_keyword(
            text,
            custom_keywords=config.get("custom_buy_keywords"),
            default_keywords=config.get("buy_keywords"),
        )
        if keyword:
            clicked = await click_keyword(page, keyword)
            if clicked:
                click_count += 1
                print("[CLICK] {} #{}".format(keyword, click_count))
            else:
                print("[WARN] Keyword visible but click failed: {}".format(keyword))

        await page.wait_for_timeout(int(poll_interval * 1000))
    return FlowResult(False, "timeout", "运行超时")


async def run(config_path):
    config = load_config(config_path)
    user_data_dir = Path(config["user_data_dir"]).resolve()
    poll_interval = max(int(config["poll_interval_ms"]), 50) / 1000
    deadline = time.time() + int(config["max_runtime_sec"])

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            str(user_data_dir),
            headless=bool(config["headless"]),
            viewport={"width": 1280, "height": 900},
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(config["target_url"], wait_until="domcontentloaded")

        print("[INFO] Browser opened.")
        print("[INFO] Login manually if needed. The script will not save passwords or export cookies.")
        print("[INFO] Flow mode: {}".format(config["flow_mode"]))
        try:
            result = FlowResult(False, "not_started", "")
            if config["flow_mode"] != "keyword_only":
                flow = get_flow(config["platform"])
                result = await flow(page, config, print)
                print("[FLOW] {}: {}".format(result.reason, result.message))
                if result.reason in {"unsupported_web_purchase", "captcha_or_verify", "login_required", "mobile_url"}:
                    if "message" in dir(result) and result.message:
                        print("[INFO] {}".format(result.message))
                    return
                if result.reason in {"pre_submit_stop", "ready_to_submit", "submitted", "order_page"}:
                    print("[INFO] Flow completed. Browser is waiting for manual operation.")
                    return

            if config["flow_mode"] == "keyword_only" or should_fallback_to_keywords(config["flow_mode"], result):
                print("[INFO] Falling back to keyword mode.")
                await keyword_loop(page, config, deadline)
        finally:
            print("[INFO] Finished. Browser is waiting for manual operation.")
            await wait_for_manual_close()


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Windows web ticket helper")
    parser.add_argument(
        "--config",
        default="config/web_damai.example.json",
        help="Path to web helper config JSON",
    )
    args = parser.parse_args()

    asyncio.run(run(args.config))


if __name__ == "__main__":
    main()
