import unittest

from web_grabber.dashboard import Runner, build_config_from_form, parse_keyword_lines, render_page


class DashboardTests(unittest.TestCase):
    def test_parse_keyword_lines_splits_commas_and_newlines(self):
        self.assertEqual(
            parse_keyword_lines("立即购买, 选座\n抢购\n"),
            ["立即购买", "选座", "抢购"],
        )

    def test_build_config_from_form_preserves_safe_submit_boundary(self):
        config = build_config_from_form(
            {
                "platform": "maoyan",
                "target_url": "https://example.com/show",
                "user_data_dir": ".browser-profile/maoyan",
                "poll_interval_ms": "80",
                "max_runtime_sec": "300",
                "target_date": "周六",
                "target_price": "看台580",
                "buyer_names": "张三\n李四",
                "flow_mode": "auto",
                "custom_buy_keywords": "特惠选座\n选座",
                "buy_keywords": "购买,抢购",
            }
        )

        self.assertEqual(config["platform"], "maoyan")
        self.assertEqual(config["target_date"], "周六")
        self.assertEqual(config["target_price"], "看台580")
        self.assertEqual(config["buyer_names"], ["张三", "李四"])
        self.assertEqual(config["flow_mode"], "auto")
        self.assertEqual(config["custom_buy_keywords"], ["特惠选座", "选座"])
        self.assertEqual(config["buy_keywords"], ["购买", "抢购"])
        self.assertTrue(config["stop_before_submit"])
        self.assertFalse(config["auto_submit"])

    def test_build_config_from_form_mobile_mode(self):
        config = build_config_from_form(
            {
                "mode": "mobile",
                "platform": "damai",
                "appium_server_url": "http://127.0.0.1:4723",
                "appium_command": r"C:\Users\me\AppData\Roaming\npm\appium.cmd",
                "search_keyword": "周深",
                "target_city": "深圳",
                "target_dates": "12.06",
                "target_prices": "内场1199",
                "buyer_names": "张三",
                "price_index": "3",
                "max_retries": "5",
                "submit_mode": "manual_submit",
            }
        )

        self.assertEqual(config["mode"], "mobile")
        self.assertEqual(config["appium_server_url"], "http://127.0.0.1:4723")
        self.assertEqual(config["appium_command"], r"C:\Users\me\AppData\Roaming\npm\appium.cmd")
        self.assertEqual(config["search_keyword"], "周深")
        self.assertEqual(config["target_city"], "深圳")
        self.assertEqual(config["target_dates"], ["12.06"])
        self.assertEqual(config["target_prices"], ["内场1199"])
        self.assertEqual(config["price_index"], 3)
        self.assertEqual(config["max_retries"], 5)
        self.assertTrue(config["stop_before_submit"])
        self.assertFalse(config["auto_submit"])

    def test_build_config_submit_mode_auto_submit(self):
        config = build_config_from_form(
            {
                "target_url": "https://example.com",
                "submit_mode": "auto_submit",
            }
        )
        self.assertTrue(config["auto_submit"])
        self.assertFalse(config["stop_before_submit"])

    def test_render_page_preserves_zero_price_index(self):
        html = render_page().decode("utf-8")
        self.assertIn('name="price_index" type="number" value="0"', html)
        self.assertIn("搜索关键词（监控跑偏找回必填）", html)

    def test_runner_uses_unbuffered_python_for_realtime_logs(self):
        runner = Runner()
        cmd = runner.build_command("mobile", "config/web_dashboard.local.json")

        self.assertEqual(cmd[1], "-u")

    def test_runner_logs_start_command_for_diagnosis(self):
        runner = Runner()
        runner.running_mode = "mobile"
        runner._append("[DASHBOARD] 命令: python -u run_mobile_grabber.py")

        self.assertIn("命令: python -u run_mobile_grabber.py", "\n".join(runner.snapshot()))

    def test_render_page_auto_refreshes_logs(self):
        html = render_page().decode("utf-8")

        self.assertIn("setInterval(refreshLogs", html)
        self.assertIn('id="log-output"', html)

    def test_render_page_escapes_newline_in_log_refresh_javascript(self):
        html = render_page().decode("utf-8")

        self.assertIn("join(String.fromCharCode(10))", html)
        self.assertNotIn("join('\n')", html)


if __name__ == "__main__":
    unittest.main()
