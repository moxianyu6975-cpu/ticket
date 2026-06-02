import json
import tempfile
import unittest
from pathlib import Path

from web_grabber.core import load_config, merge_config
from web_grabber.platform_flows.mobile_damai import (
    _candidate_appium_commands,
    _command_for_appium_path,
    _popen_command_for_appium,
)


class MobileConfigTests(unittest.TestCase):
    def test_mobile_config_loads_without_target_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({
                "mode": "mobile",
                "platform": "damai",
                "search_keyword": "周深",
                "buyer_names": ["张三"],
            }), encoding="utf-8")

            config = load_config(path)
            self.assertEqual(config["mode"], "mobile")
            self.assertEqual(config["search_keyword"], "周深")

    def test_mobile_defaults(self):
        config = merge_config({"mode": "mobile"})
        self.assertEqual(config["appium_server_url"], "http://127.0.0.1:4723")
        self.assertEqual(config["price_index"], 0)
        self.assertEqual(config["max_retries"], 3)
        self.assertEqual(config["device_name"], "")
        self.assertTrue(config["stop_before_submit"])

    def test_mobile_stop_before_submit(self):
        config = merge_config({"mode": "mobile", "stop_before_submit": True})
        self.assertTrue(config["stop_before_submit"])
        self.assertFalse(config["auto_submit"])

    def test_candidate_appium_commands_include_windows_npm_locations(self):
        commands = _candidate_appium_commands()
        flattened = [" ".join(command) for command in commands]

        self.assertIn("appium", flattened[0])
        self.assertTrue(any("AppData" in command and "npm" in command for command in flattened))

    def test_candidate_appium_commands_prefer_configured_command(self):
        commands = _candidate_appium_commands({"appium_command": r"C:\tools\appium.cmd"})

        self.assertEqual(commands[0], [r"C:\tools\appium.cmd"])

    def test_candidate_appium_commands_wrap_powershell_script(self):
        commands = _candidate_appium_commands({"appium_command": r"C:\tools\appium.ps1"})

        self.assertEqual(commands[0], ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", r"C:\tools\appium.ps1"])

    def test_appium_command_accepts_powershell_get_command_expression(self):
        command = _command_for_appium_path("(Get-Command appium).Source")

        self.assertEqual(command, ["powershell-expression", "(Get-Command appium).Source"])

    def test_popen_command_wraps_cmd_files(self):
        command = _popen_command_for_appium([r"C:\tools\appium.cmd"], "127.0.0.1", "4723")

        self.assertEqual(command, ["cmd", "/c", r"C:\tools\appium.cmd", "--address", "127.0.0.1", "--port", "4723"])


if __name__ == "__main__":
    unittest.main()
