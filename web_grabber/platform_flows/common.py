from dataclasses import dataclass
import re


@dataclass
class FlowResult:
    success: bool
    reason: str
    message: str = ""


def compact_text(value):
    return re.sub(r"\s+", "", value or "")


def match_preferred_text(text, preferred):
    if not preferred:
        return True
    return compact_text(preferred) in compact_text(text)


def page_state_from_text(text):
    compact = compact_text(text)
    if any(token in compact for token in ["该渠道不支持购票", "请到大麦APP购买", "请至大麦App购买", "移步至大麦APP", "移步至大麦App"]):
        return "unsupported_web_purchase"
    if any(token in compact for token in ["验证中心", "安全验证", "请完成验证", "滑块验证"]):
        return "captcha_or_verify"
    if any(token in compact for token in ["请先登录", "登录后查看", "扫码登录"]):
        return "login_required"
    if any(token in compact for token in ["提交订单", "确认订单", "确认提交"]):
        return "submit_page"
    if any(token in compact for token in ["收银台", "支付", "付款"]):
        return "payment_page"
    if any(token in compact for token in ["缺货登记", "已售罄", "暂无库存"]):
        return "out_of_stock"
    return "normal"


def should_fallback_to_keywords(flow_mode, result):
    return flow_mode == "auto" and not result.success and result.reason in {
        "not_found",
        "click_failed",
        "not_implemented",
    }
