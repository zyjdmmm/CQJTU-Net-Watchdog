# -*- coding: utf-8 -*-
"""Offline tests for Windows launch/activation behavior."""
import os
import sys
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_DIR = os.path.join(ROOT, "watchdog_script")
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import modern_ui  # noqa: E402
import startup_manager  # noqa: E402


class LaunchBehaviorTests(unittest.TestCase):
    def test_panel_title_matches_settings_and_help(self):
        settings_title = "重庆交通大学网络看门狗 · 设置与帮助"
        help_title = "重庆交通大学网络看门狗 · 使用帮助"
        self.assertTrue(modern_ui._panel_title_matches(settings_title, "settings"))
        self.assertFalse(modern_ui._panel_title_matches(settings_title, "help"))
        self.assertTrue(modern_ui._panel_title_matches(help_title, "help"))
        self.assertFalse(modern_ui._panel_title_matches(help_title, "settings"))
        self.assertTrue(modern_ui._panel_title_matches(help_title, None))
        self.assertFalse(modern_ui._panel_title_matches("其他窗口", None))

    def test_startup_command_requests_tray_only_autostart(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            cmd = startup_manager._startup_command()
        self.assertIn("--autostart", cmd)
        self.assertTrue(cmd.startswith('"'))

    @unittest.skipUnless(os.name == "nt", "Win32 named event test")
    def test_activation_event_roundtrip(self):
        name = "CampusNetTest_Activation_%d" % os.getpid()
        handle = modern_ui.create_activation_event(name)
        self.assertTrue(handle, "failed to create activation event")
        stop_event = threading.Event()
        called = threading.Event()
        listener = threading.Thread(
            target=modern_ui.listen_activation_event,
            args=(handle, stop_event, called.set, None),
            daemon=True,
        )
        listener.start()
        try:
            self.assertTrue(modern_ui.signal_activation_event(name, wait_seconds=1.0))
            self.assertTrue(called.wait(2.0), "activation callback was not invoked")
        finally:
            stop_event.set()
            listener.join(2.0)
            modern_ui.close_activation_event(handle)


if __name__ == "__main__":
    unittest.main(verbosity=2)