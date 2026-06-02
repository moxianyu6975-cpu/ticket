from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from ..core import mask_name, compact_text
from .common import FlowResult, match_preferred_text, page_state_from_text


DATE_LABELS = ["场次", "时间", "日期"]
PRICE_LABELS = ["票档", "价格", "票价"]
BUY_TEXTS = ["立即预订", "立即购买", "立即购票", "选座购买", "选座", "购买", "抢购", "预订"]
SKIP_DATE_KEYWORDS = ["无票", "售罄"]
SKIP_PRICE_KEYWORDS = ["缺", "缺货", "售罄", "无票"]
SUBMIT_TEXTS = ["立即提交", "提交订单", "提交", "确认", "立即支付", "去支付"]


def is_mobile_damai_url(url):
    return "m.damai.cn" in (url or "")


def is_damai_detail_url(url):
    return "detail.damai.cn" in (url or "")


def choose_preferred(options, preferred_list):
    for preferred in preferred_list:
        for option in options:
            if match_preferred_text(option, preferred):
                return option
    return None


# ---------------------------------------------------------------------------
# Generic click helpers
# ---------------------------------------------------------------------------

async def click_text(page, text, timeout=700):
    locators = [
        page.get_by_role("button", name=text),
        page.get_by_text(text, exact=False),
    ]
    for locator in locators:
        try:
            target = locator.first
            if await target.count() == 0:
                continue
            await target.click(timeout=timeout)
            return True
        except (PlaywrightTimeoutError, Exception):
            continue
    return False


async def click_option(page, preferred, labels, log, stage):
    if preferred:
        candidates = page.get_by_text(preferred, exact=False)
        count = await candidates.count()
        for index in range(min(count, 20)):
            candidate = candidates.nth(index)
            try:
                text = await candidate.inner_text(timeout=300)
                if match_preferred_text(text, preferred):
                    await candidate.click(timeout=600)
                    log("[FLOW] 选择{}: {}".format(stage, text.replace("\n", " ")))
                    return True
            except Exception:
                continue
        return False

    for label in labels:
        candidates = page.get_by_text(label, exact=False)
        count = await candidates.count()
        for index in range(min(count, 20)):
            candidate = candidates.nth(index)
            try:
                await candidate.click(timeout=500)
                log("[FLOW] 尝试选择默认{}: {}".format(stage, label))
                return True
            except Exception:
                continue
    return False


# ---------------------------------------------------------------------------
# Detail page selection (ported from concert.py)
# ---------------------------------------------------------------------------

async def _select_by_css_and_text(page, css_selector, preferred_list, skip_keywords, log, stage):
    """Try CSS class selector first, fall back to text search."""
    # Method 1: CSS class-based
    if css_selector:
        try:
            container = page.locator(css_selector)
            if await container.count() > 0:
                items = container.first.locator(":scope > *")
                item_count = await items.count()
                options = []
                for i in range(min(item_count, 30)):
                    try:
                        text = (await items.nth(i).inner_text(timeout=300)).strip()
                        if text:
                            options.append((items.nth(i), text))
                    except Exception:
                        continue

                if options and preferred_list:
                    chosen = choose_preferred(
                        [t for _, t in options],
                        preferred_list if isinstance(preferred_list, list) else [preferred_list],
                    )
                    if chosen:
                        for elem, text in options:
                            if text == chosen:
                                if not any(kw in text for kw in (skip_keywords or [])):
                                    await elem.click(timeout=600)
                                    log("[FLOW] 选择{}: {}".format(stage, text.replace("\n", " ")))
                                    return True
                elif options:
                    # No preference, try each
                    for elem, text in options:
                        if not any(kw in text for kw in (skip_keywords or [])):
                            await elem.click(timeout=600)
                            log("[FLOW] 选择{}: {}".format(stage, text.replace("\n", " ")))
                            return True
        except Exception:
            pass

    # Method 2: Text-based search fallback
    search_terms = preferred_list if isinstance(preferred_list, list) else [preferred_list] if preferred_list else []
    for term in search_terms:
        if not term:
            continue
        candidates = page.get_by_text(term, exact=False)
        count = await candidates.count()
        for index in range(min(count, 15)):
            try:
                text = (await candidates.nth(index).inner_text(timeout=300)).strip()
                if not text or any(kw in text for kw in (skip_keywords or [])):
                    continue
                if match_preferred_text(text, term):
                    await candidates.nth(index).click(timeout=600)
                    log("[FLOW] 选择{}: {}".format(stage, text.replace("\n", " ")))
                    return True
            except Exception:
                continue

    log("[FLOW] 未找到目标{}".format(stage))
    return False


async def select_city(page, config, log):
    city = config.get("target_city", "")
    if not city:
        return True
    log("[FLOW] 选择城市: {}".format(city))
    return await _select_by_css_and_text(
        page, ".bui-dm-tour .tour-card", [city], None, log, "城市"
    )


async def select_date(page, config, log):
    dates = config.get("target_dates", [])
    single = config.get("target_date", "")
    if single and single not in dates:
        dates = [single] + dates
    if not dates:
        return True
    log("[FLOW] 选择场次: {}".format(dates))
    return await _select_by_css_and_text(
        page, ".sku-times-card .bui-dm-sku-card-item", dates,
        SKIP_DATE_KEYWORDS, log, "场次"
    )


async def select_price(page, config, log):
    prices = config.get("target_prices", [])
    single = config.get("target_price", "")
    if single and single not in prices:
        prices = [single] + prices
    if not prices:
        return True
    log("[FLOW] 选择票档: {}".format(prices))
    return await _select_by_css_and_text(
        page, ".sku-tickets-card .item-content", prices,
        SKIP_PRICE_KEYWORDS, log, "票档"
    )


async def select_quantity(page, config, log):
    ticket_count = config.get("ticket_count", 1)
    if ticket_count <= 1:
        return True
    clicks_needed = ticket_count - 1
    log("[FLOW] 选择数量: {} 张 (需点击 +{} 次)".format(ticket_count, clicks_needed))

    # Method 1: CSS + button selectors
    plus_selectors = [
        ".cafe-c-input-number .handler-up",
        ".cafe-c-input-number-handler-up",
        ".number_right_info a:last-child",
        "a.handler-up",
    ]
    for selector in plus_selectors:
        try:
            btns = page.locator(selector)
            if await btns.count() > 0:
                btn = btns.first
                for _ in range(clicks_needed):
                    await btn.click(timeout=500)
                    await page.wait_for_timeout(100)
                log("[FLOW] 数量已选择")
                return True
        except Exception:
            continue

    # Method 2: JavaScript direct set
    try:
        result = await page.evaluate("""(count) => {
            const input = document.querySelector('.cafe-c-input-number-input') ||
                          document.querySelector('input[class*="input-number"]');
            if (input) {
                input.value = String(count);
                input.dispatchEvent(new Event('input', {bubbles: true}));
                input.dispatchEvent(new Event('change', {bubbles: true}));
                return true;
            }
            return false;
        }""", ticket_count)
        if result:
            log("[FLOW] 数量已通过JS设置为 {}".format(ticket_count))
            return True
    except Exception:
        pass

    log("[WARN] 未找到数量选择器，使用默认数量 1")
    return False


async def wait_for_buy_button(page, config, log, deadline):
    """Poll for buy/booking button, click it, wait for order page."""
    import time
    poll_ms = max(int(config.get("poll_interval_ms", 120)), 50)

    while time.time() < deadline:
        # Check if we've reached the order confirmation page
        text = await page.locator("body").inner_text(timeout=1500)
        state = page_state_from_text(text)
        if state in ("submit_page", "payment_page"):
            return FlowResult(True, "order_page", "已进入订单确认页")

        # Try buy button via class
        for cls in ["buy__button__text", "buy-link"]:
            try:
                el = page.locator(".{}".format(cls)).first
                if await el.count() > 0:
                    btn_text = (await el.inner_text(timeout=300)).strip()
                    if btn_text == "提交缺货登记":
                        log("[FLOW] 缺货登记，刷新等待...")
                        await page.reload(wait_until="domcontentloaded")
                        continue
                    if btn_text in ("立即预订", "立即购买", "选座购买", "缺货登记"):
                        log("[FLOW] 检测到按钮: {}".format(btn_text))
                        await el.click(timeout=600)
                        await page.wait_for_timeout(500)
                        # Check if redirected to order page
                        new_text = await page.locator("body").inner_text(timeout=1500)
                        new_state = page_state_from_text(new_text)
                        if new_state in ("submit_page", "payment_page"):
                            return FlowResult(True, "order_page", "已进入订单确认页")
            except Exception:
                pass

        # Try buy button texts directly
        for buy_text in BUY_TEXTS:
            try:
                btn = page.get_by_text(buy_text, exact=False).first
                if await btn.count() > 0:
                    await btn.click(timeout=600)
                    log("[FLOW] 点击: {}".format(buy_text))
                    await page.wait_for_timeout(500)
                    new_text = await page.locator("body").inner_text(timeout=1500)
                    new_state = page_state_from_text(new_text)
                    if new_state in ("submit_page", "payment_page"):
                        return FlowResult(True, "order_page", "已进入订单确认页")
            except Exception:
                continue

        await page.wait_for_timeout(poll_ms)

    return FlowResult(False, "timeout", "等待购买按钮超时")


# ---------------------------------------------------------------------------
# Buyer selection (ported from concert.py _try_select_user_method1-4)
# ---------------------------------------------------------------------------

async def _try_select_buyer_by_div(page, name):
    """Method 1: Find div containing name, click nearby checkbox/icon."""
    try:
        divs = page.locator("xpath=//div[contains(text(), '{}')]".format(name))
        count = await divs.count()
        best = None
        for i in range(min(count, 10)):
            try:
                text = (await divs.nth(i).inner_text(timeout=300)).strip()
                if text == name:
                    best = divs.nth(i)
                    break
                if len(text) < 30 and name in text and best is None:
                    best = divs.nth(i)
            except Exception:
                continue

        if not best:
            return False

        # Try clicking nearby checkbox/icon
        checkbox_xpaths = [
            "xpath=following-sibling::*//i[contains(@class, 'iconfont')]",
            "xpath=following-sibling::*[1]//i",
            "xpath=following-sibling::i",
            "xpath=..//i[contains(@class, 'icon')]",
            "xpath=..//i[contains(@class, 'check')]",
            "xpath=../..//input[@type='checkbox']",
            "xpath=..//label",
        ]
        for sel in checkbox_xpaths:
            try:
                cb = best.locator(sel).first
                if await cb.count() > 0:
                    await cb.evaluate("el => el.click()")
                    await page.wait_for_timeout(120)
                    return True
            except Exception:
                continue

        # Click the div itself
        await best.evaluate("el => el.click()")
        await page.wait_for_timeout(120)
        return True
    except Exception:
        return False


async def _try_select_buyer_by_checkbox(page, name):
    """Method 2: Find checkbox + label matching name."""
    try:
        labels = page.locator("label")
        count = await labels.count()
        for i in range(min(count, 30)):
            try:
                text = (await labels.nth(i).inner_text(timeout=300)).strip()
                if name in text:
                    label_for = await labels.nth(i).get_attribute("for")
                    if label_for:
                        checkbox = page.locator("#{}".format(label_for))
                        if await checkbox.count() > 0:
                            is_checked = await checkbox.is_checked()
                            if not is_checked:
                                await checkbox.click(timeout=500)
                                await page.wait_for_timeout(120)
                                return True
            except Exception:
                continue
    except Exception:
        pass
    return False


async def _try_select_buyer_by_click(page, name):
    """Method 3: Simple text click."""
    try:
        el = page.get_by_text(name, exact=True).first
        if await el.count() > 0:
            await el.click(timeout=500)
            await page.wait_for_timeout(120)
            return True
    except Exception:
        pass
    return False


async def _try_select_buyer_by_js(page, name):
    """Method 4: JavaScript-based find and click."""
    try:
        result = await page.evaluate("""(name) => {
            const divs = document.getElementsByTagName('div');
            for (let i = 0; i < divs.length; i++) {
                if (divs[i].textContent.trim() === name && divs[i].offsetParent !== null) {
                    // Look for icon/checkbox nearby
                    let sibling = divs[i].nextElementSibling;
                    if (sibling) {
                        let icons = sibling.getElementsByTagName('i');
                        for (let j = 0; j < icons.length; j++) {
                            if (icons[j].className.indexOf('iconfont') !== -1) {
                                icons[j].click();
                                return true;
                            }
                        }
                    }
                    // Click div itself
                    divs[i].click();
                    return true;
                }
            }
            return false;
        }""", name)
        if result:
            await page.wait_for_timeout(120)
            return True
    except Exception:
        pass
    return False


async def select_buyers(page, config, log):
    """Select buyers on the order confirmation page."""
    buyer_names = config.get("buyer_names", [])
    ticket_count = config.get("ticket_count", max(len(buyer_names), 1))
    names_to_select = buyer_names[:ticket_count]

    if not names_to_select:
        return True

    log("[FLOW] 选择购票人: {} 名".format(len(names_to_select)))

    # Wait for buyer elements to load
    try:
        await page.wait_for_timeout(1000)
    except Exception:
        pass

    selected = 0
    for name in names_to_select:
        if await _try_select_buyer_by_div(page, name):
            selected += 1
        elif await _try_select_buyer_by_checkbox(page, name):
            selected += 1
        elif await _try_select_buyer_by_click(page, name):
            selected += 1
        elif await _try_select_buyer_by_js(page, name):
            selected += 1
        else:
            log("[WARN] 未找到购票人: {}".format(mask_name(name)))

    log("[FLOW] 已选择 {}/{} 个购票人".format(selected, len(names_to_select)))
    return selected > 0


# ---------------------------------------------------------------------------
# Order submission (ported from concert.py _submit_order)
# ---------------------------------------------------------------------------

async def try_submit_order(page, config, log):
    """Attempt to submit the order using multiple fallback methods."""
    # Method 1-2: Text-based search
    for text in SUBMIT_TEXTS:
        for tag_sel in [
            page.get_by_text(text, exact=False),
        ]:
            try:
                el = tag_sel.first
                if await el.count() > 0:
                    await el.click(timeout=800)
                    log("[FLOW] 订单已提交 (text: {})".format(text))
                    return True
            except Exception:
                continue

    # Method 3: view-name attribute
    try:
        el = page.locator("[view-name='TextView'] >> text=提交").first
        if await el.count() > 0:
            await el.evaluate("el => el.parentElement.click()")
            log("[FLOW] 订单已提交 (view-name)")
            return True
    except Exception:
        pass

    # Method 4: CSS class-based
    for cls in ["submit-button", "submit-btn", "confirm-button", "bui-btn-contained"]:
        try:
            el = page.locator(".{}".format(cls)).first
            if await el.count() > 0:
                await el.click(timeout=800)
                log("[FLOW] 订单已提交 (class: {})".format(cls))
                return True
        except Exception:
            continue

    # Method 5: XPath fallback
    try:
        el = page.locator("#dmOrderSubmitBlock_DmOrderSubmitBlock >> div >> div >> div >> div >> div").last
        if await el.count() > 0:
            await el.click(timeout=800)
            log("[FLOW] 订单已提交 (xpath fallback)")
            return True
    except Exception:
        pass

    log("[WARN] 所有提交方法均失败，请手动提交")
    return False


# ---------------------------------------------------------------------------
# Main flow
# ---------------------------------------------------------------------------

async def run(page, config, log):
    import time

    if is_mobile_damai_url(config.get("target_url")):
        return FlowResult(
            False, "unsupported_web_purchase",
            "页面已跳转到移动端 m.damai.cn，请使用移动端模式: python run_mobile_grabber.py"
        )

    text = await page.locator("body").inner_text(timeout=1500)
    state = page_state_from_text(text)
    if state == "unsupported_web_purchase":
        return FlowResult(
            False, "unsupported_web_purchase",
            "该页面不支持网页购票，请使用移动端模式: python run_mobile_grabber.py"
        )
    if state in {"captcha_or_verify", "login_required"}:
        return FlowResult(False, state, "页面状态: {}".format(state))

    # Mobile redirect check after page load
    if is_mobile_damai_url(page.url):
        return FlowResult(
            False, "unsupported_web_purchase",
            "页面已跳转到移动端，请使用移动端模式: python run_mobile_grabber.py"
        )

    # Phase 1: Select city, date, price, quantity on detail page
    await select_city(page, config, log)
    await page.wait_for_timeout(120)

    await select_date(page, config, log)
    await page.wait_for_timeout(120)

    await select_price(page, config, log)
    await page.wait_for_timeout(120)

    await select_quantity(page, config, log)

    # Phase 2: Wait for and click buy button
    deadline = time.time() + int(config.get("max_runtime_sec", 600))
    result = await wait_for_buy_button(page, config, log, deadline)

    if not result.success:
        # Fallback to keyword-based click
        for buy_text in BUY_TEXTS:
            if await click_text(page, buy_text):
                log("[FLOW] 关键词兜底点击: {}".format(buy_text))
                result = FlowResult(True, "clicked_buy", "关键词兜底已点击")
                break

    if not result.success:
        return result

    # Phase 3: Order confirmation page
    await page.wait_for_timeout(1500)

    # Re-check page state
    text = await page.locator("body").inner_text(timeout=1500)
    state = page_state_from_text(text)
    if state == "unsupported_web_purchase":
        return FlowResult(
            False, "unsupported_web_purchase",
            "订单页跳转到移动端，请使用移动端模式"
        )

    # Select buyers
    await select_buyers(page, config, log)

    # Safety boundary
    if config.get("stop_before_submit", True):
        log("[STOP] 安全边界：已停在提交前，请手动确认并提交订单")
        return FlowResult(True, "pre_submit_stop", "已选完购票人，请手动提交")

    # Auto-submit (only when explicitly enabled)
    if config.get("auto_submit"):
        await try_submit_order(page, config, log)
        return FlowResult(True, "submitted", "订单已提交")

    return FlowResult(True, "ready_to_submit", "购票人已选择，请手动提交")
