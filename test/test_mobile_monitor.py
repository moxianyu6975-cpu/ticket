import unittest

from web_grabber.platform_flows.mobile_damai import DamaiMobileBot


class FakeElement:
    def __init__(self, text="", clickable=False, parent=None, rect=None, element_id="el"):
        self.text = text
        self.parent = parent
        self.rect = rect or {"x": 10, "y": 20, "width": 100, "height": 40}
        self.id = element_id
        self._clickable = clickable

    def get_attribute(self, name):
        if name == "clickable":
            return "true" if self._clickable else "false"
        if name == "text":
            return self.text
        return ""

    def find_element(self, by=None, value=None):
        if value == ".." and self.parent:
            return self.parent
        raise Exception("no parent")


class FakeDriver:
    def __init__(self, page_source, elements=None, next_source=None):
        self.page_source = page_source
        self.elements = elements or []
        self.next_source = next_source
        self.scripts = []
        self.clicked = []
        self.typed = []
        self.window_size = {"width": 1080, "height": 2400}

    def get_window_size(self):
        return self.window_size

    def execute_script(self, script, args):
        self.scripts.append((script, args))
        self.clicked.append(args)
        if self.next_source:
            self.page_source = self.next_source

    def find_elements(self, by=None, value=None):
        return list(self.elements)

    def find_element(self, by=None, value=None):
        if self.elements:
            return self.elements[0]
        raise Exception("not found")


class MobileMonitorTests(unittest.TestCase):
    def bot(self, source, elements=None, next_source=None, config=None):
        merged = {
            "monitor_only": True,
            "search_keyword": "周深",
            "max_runtime_sec": 1,
            "poll_interval_ms": 1,
            "buyer_names": ["张三"],
        }
        if config:
            merged.update(config)
        bot = DamaiMobileBot(merged)
        bot.driver = FakeDriver(source, elements=elements, next_source=next_source)
        return bot

    def test_detects_mobile_page_states(self):
        bot = self.bot("项目详情 立即购买")
        self.assertEqual(bot.detect_page_state(), "detail")
        bot.driver.page_source = "请选择票档 确定"
        self.assertEqual(bot.detect_page_state(), "sku")
        bot.driver.page_source = "观演人 立即提交"
        self.assertEqual(bot.detect_page_state(), "buyer")
        bot.driver.page_source = "首页 搜索"
        self.assertEqual(bot.detect_page_state(), "home")
        bot.driver.page_source = "登录 验证码"
        self.assertEqual(bot.detect_page_state(), "blocked")
        bot.driver.page_source = "完全不认识的页面"
        self.assertEqual(bot.detect_page_state(), "unknown")

    def test_monitor_detail_page_clicks_bottom_right_coordinate_first(self):
        bot = self.bot("项目详情 预约", next_source="请选择票档 确定")

        self.assertTrue(bot.monitor_buy_entry(log=lambda msg: None))

        self.assertEqual(bot.driver.clicked[0]["x"], 842)
        self.assertEqual(bot.driver.clicked[0]["y"], 2256)

    def test_monitor_falls_back_to_keyword_when_coordinate_does_not_advance(self):
        parent = FakeElement(text="", clickable=True, rect={"x": 700, "y": 2100, "width": 300, "height": 120})
        text = FakeElement(text="立即购买", clickable=False, parent=parent)
        bot = self.bot("项目详情 预约", elements=[text])

        self.assertTrue(bot.try_keyword_buy_click(log=lambda msg: None))

        self.assertEqual(bot.driver.clicked[-1]["x"], 850)
        self.assertEqual(bot.driver.clicked[-1]["y"], 2160)

    def test_monitor_does_not_click_blocked_or_unknown_pages(self):
        bot = self.bot("登录 验证码")

        self.assertFalse(bot.monitor_buy_entry(log=lambda msg: None))
        self.assertEqual(bot.driver.clicked, [])

    def test_recover_search_page_uses_search_keyword(self):
        search_box = FakeElement(text="搜索", clickable=True)
        result = FakeElement(text="周深 演唱会", clickable=True)
        bot = self.bot("首页 搜索", elements=[search_box, result], next_source="项目详情 立即购买")

        self.assertTrue(bot.recover_to_detail_page(log=lambda msg: None))
        self.assertIn("周深", bot.driver.typed)
        self.assertEqual(bot.detect_page_state(), "detail")

    def test_reserved_detail_state_reports_reason(self):
        bot = self.bot('<node text="预约抢票" resource-id="cn.damai:id/tv_left_main_text" clickable="false" />')

        signal = bot.inspect_page_state()

        self.assertEqual(signal.state, "detail_reserved")
        self.assertIn("预约抢票", signal.reason)
        self.assertTrue(signal.candidates)

    def test_page_state_uses_content_desc_and_resource_id(self):
        bot = self.bot('<node content-desc="预约抢票" resource-id="cn.damai:id/trade_project_detail_purchase_status_bar_container_fl" class="android.widget.FrameLayout" clickable="true" />')

        signal = bot.inspect_page_state()

        self.assertEqual(signal.state, "detail_reserved")
        self.assertIn("content-desc", signal.reason)

    def test_unknown_page_has_diagnostic_summary(self):
        bot = self.bot('<node text="abc" resource-id="id/foo" class="android.widget.TextView" clickable="false" />')

        signal = bot.inspect_page_state()

        self.assertEqual(signal.state, "unknown")
        self.assertIn("text=abc", signal.summary)
        self.assertIn("resource-id=id/foo", signal.summary)

    def test_monitor_reserved_detail_logs_waiting_reason(self):
        logs = []
        bot = self.bot('<node text="预约抢票" resource-id="cn.damai:id/tv_left_main_text" />')

        self.assertFalse(bot.monitor_buy_entry(log=logs.append))

        joined = "\n".join(logs)
        self.assertIn("detail_reserved", joined)
        self.assertIn("预约阶段", joined)


if __name__ == "__main__":
    unittest.main()
