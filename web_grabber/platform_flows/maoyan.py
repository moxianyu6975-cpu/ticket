from .common import FlowResult, page_state_from_text


BUY_TEXTS = ["立即购买", "立即购票", "特惠选座", "选座", "购票", "购买", "抢购", "预订"]


async def run(page, config, log):
    text = await page.locator("body").inner_text(timeout=1500)
    state = page_state_from_text(text)
    if state == "captcha_or_verify":
        return FlowResult(False, "captcha_or_verify", "猫眼页面进入验证中心，请手动完成验证后重试")
    if state in {"login_required", "submit_page", "payment_page"}:
        return FlowResult(False, state, "页面状态: {}".format(state))

    for buy_text in BUY_TEXTS:
        try:
            locator = page.get_by_text(buy_text, exact=False).first
            if await locator.count() == 0:
                continue
            await locator.click(timeout=700)
            log("[FLOW] 猫眼实验流程点击入口: {}".format(buy_text))
            return FlowResult(True, "clicked_buy", "已点击购票入口")
        except Exception:
            continue

    return FlowResult(False, "not_found", "猫眼实验流程未找到购票入口")
