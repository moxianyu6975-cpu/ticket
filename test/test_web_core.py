import json
import tempfile
import unittest
from pathlib import Path

from web_grabber.core import (
    DEFAULT_CONFIG,
    find_first_keyword,
    normalize_flow_mode,
    is_submit_like,
    load_config,
    merge_config,
    mask_name,
    normalize_text_list,
)
from web_grabber.platform_flows.common import (
    FlowResult,
    match_preferred_text,
    page_state_from_text,
    should_fallback_to_keywords,
)
from web_grabber.platform_flows.damai import is_mobile_damai_url
from web_grabber.platform_flows.damai import choose_preferred, is_damai_detail_url


class WebCoreTests(unittest.TestCase):
    def test_merge_config_keeps_safe_defaults(self):
        config = merge_config({"target_url": "https://example.com/item"})

        self.assertEqual(config["target_url"], "https://example.com/item")
        self.assertTrue(config["stop_before_submit"])
        self.assertFalse(config["auto_submit"])
        self.assertEqual(config["submit_mode"], "manual_submit")
        self.assertEqual(config["platform"], DEFAULT_CONFIG["platform"])

    def test_load_config_rejects_missing_target_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"platform": "damai"}), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "target_url"):
                load_config(path)

    def test_find_first_keyword_prefers_custom_then_defaults(self):
        keyword = find_first_keyword(
            "特惠 选座",
            custom_keywords=["特惠选座"],
            default_keywords=["购买", "选座"],
        )

        self.assertEqual(keyword, "特惠选座")

    def test_submit_like_uses_submit_and_payment_keywords(self):
        config = merge_config(
            {
                "target_url": "https://example.com/item",
                "submit_keywords": ["提交订单"],
                "payment_keywords": ["收银台"],
            }
        )

        self.assertTrue(is_submit_like("提交订单", config))
        self.assertTrue(is_submit_like("猫眼收银台", config))
        self.assertFalse(is_submit_like("立即购买", config))

    def test_merge_config_supports_platform_flow_fields(self):
        config = merge_config(
            {
                "target_url": "https://example.com/item",
                "target_city": "杭州",
                "target_date": "周六",
                "target_dates": ["周六", "周日"],
                "target_price": "看台",
                "target_prices": ["看台580", "内场980"],
                "ticket_count": "2",
                "buyer_names": ["张三", "李四"],
                "flow_mode": "selector_only",
            }
        )

        self.assertEqual(config["target_city"], "杭州")
        self.assertEqual(config["target_date"], "周六")
        self.assertEqual(config["target_dates"], ["周六", "周日"])
        self.assertEqual(config["target_price"], "看台")
        self.assertEqual(config["target_prices"], ["看台580", "内场980"])
        self.assertEqual(config["ticket_count"], 2)
        self.assertEqual(config["buyer_names"], ["张三", "李四"])
        self.assertEqual(config["flow_mode"], "selector_only")

    def test_manual_submit_wins_unless_auto_submit_is_explicit(self):
        manual = merge_config(
            {
                "target_url": "https://example.com/item",
                "submit_mode": "manual_submit",
                "auto_submit": True,
            }
        )
        automatic = merge_config(
            {
                "target_url": "https://example.com/item",
                "submit_mode": "auto_submit",
                "auto_submit": True,
            }
        )

        self.assertFalse(manual["auto_submit"])
        self.assertTrue(manual["stop_before_submit"])
        self.assertTrue(automatic["auto_submit"])
        self.assertFalse(automatic["stop_before_submit"])

    def test_normalize_text_list_accepts_legacy_string_and_new_list(self):
        self.assertEqual(normalize_text_list("周六, 周日\n周一"), ["周六", "周日", "周一"])
        self.assertEqual(normalize_text_list(["看台 580", "内场\n980"]), ["看台 580", "内场\n980"])

    def test_mask_name_hides_private_buyer_names_in_logs(self):
        self.assertEqual(mask_name("张三"), "张*")
        self.assertEqual(mask_name("Alex"), "A**x")
        self.assertEqual(mask_name("王"), "*")

    def test_invalid_flow_mode_defaults_to_auto(self):
        self.assertEqual(normalize_flow_mode("bad-mode"), "auto")
        self.assertEqual(normalize_flow_mode("keyword_only"), "keyword_only")

    def test_page_state_detects_unsupported_and_verification(self):
        self.assertEqual(page_state_from_text("该渠道不支持购票 请到大麦APP购买"), "unsupported_web_purchase")
        self.assertEqual(page_state_from_text("请移步至大麦APP完成购买"), "unsupported_web_purchase")
        self.assertEqual(page_state_from_text("猫眼 验证中心 请完成验证"), "captcha_or_verify")
        self.assertEqual(page_state_from_text("提交订单 确认信息"), "submit_page")
        self.assertEqual(page_state_from_text("欢迎来到演出详情页"), "normal")

    def test_match_preferred_text_handles_spacing_and_partial_match(self):
        self.assertEqual(match_preferred_text("2026-06-01 周六 19:30", "周六"), True)
        self.assertEqual(match_preferred_text("看台\n580元", "看台580"), True)
        self.assertEqual(match_preferred_text("内场 1280元", "看台"), False)

    def test_auto_flow_falls_back_to_keywords_on_not_found(self):
        result = FlowResult(False, "not_found", "结构选择器未找到购买按钮")

        self.assertTrue(should_fallback_to_keywords("auto", result))
        self.assertFalse(should_fallback_to_keywords("selector_only", result))
        self.assertFalse(should_fallback_to_keywords("keyword_only", result))

    def test_damai_mobile_url_is_rejected_before_flow(self):
        self.assertTrue(is_mobile_damai_url("https://m.damai.cn/shows/item.html?itemId=1"))
        self.assertFalse(is_mobile_damai_url("https://detail.damai.cn/item.htm?id=1"))
        self.assertTrue(is_damai_detail_url("https://detail.damai.cn/item.htm?id=1"))
        self.assertFalse(is_damai_detail_url("https://www.damai.cn/"))

    def test_choose_preferred_handles_multiple_candidates_and_compact_match(self):
        options = ["2026-06-01\n周六 19:30", "2026-06-02 周日", "看台\n580元"]

        self.assertEqual(choose_preferred(options, ["周日", "周六"]), "2026-06-02 周日")
        self.assertEqual(choose_preferred(options, ["看台580"]), "看台\n580元")
        self.assertIsNone(choose_preferred(options, ["内场"]))


if __name__ == "__main__":
    unittest.main()
