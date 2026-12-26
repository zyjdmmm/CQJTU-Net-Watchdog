# -*- coding: utf-8 -*-
"""Offline checks for v2.4: portable runtime paths, operator disconnect log,
project URL entry, and account/password hints across all platforms."""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_DIR = os.path.join(ROOT, "watchdog_script")
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

_TMP = tempfile.mkdtemp(prefix="cqjtu_v24_")
os.environ.setdefault("CAMPUS_SETTINGS_PATH", os.path.join(_TMP, "campus_settings.json"))
os.environ.setdefault("CAMPUS_SCRIPT_LOG", os.path.join(_TMP, "script_watchdog.log"))

import config_store  # noqa: E402
import modern_ui  # noqa: E402
import script_watchdog as sw  # noqa: E402

PROJECT_URL = "https://github.com/zyjdmmm/CQJTU-Net-Watchdog"
ACCOUNT_HINT = "教工号或学号"
PASSWORD_HINT = "初始密码为身份证后6位"


def _read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as f:
        return f.read()


class RuntimePathTests(unittest.TestCase):
    def test_windows_default_data_dir_is_localappdata(self):
        if os.name != "nt":
            self.skipTest("Windows-only path check")
        fake = os.path.join(_TMP, "fake_local_appdata")
        env = dict(os.environ)
        env["LOCALAPPDATA"] = fake
        env.pop("CAMPUS_DATA_DIR", None)
        with mock.patch.dict(os.environ, env, clear=True):
            path = config_store.default_data_dir()
        self.assertEqual(path, os.path.join(fake, "CQJTU-Net-Watchdog"))

    def test_data_dir_override_is_respected(self):
        with mock.patch.dict(os.environ, {"CAMPUS_DATA_DIR": _TMP}):
            self.assertEqual(config_store.default_data_dir(), os.path.abspath(_TMP))

    def test_runtime_files_are_not_next_to_exe(self):
        self.assertEqual(sw.LOG_FILE, os.environ["CAMPUS_SCRIPT_LOG"])
        self.assertEqual(sw.GATE_FILE, config_store.GATE_PATH)
        self.assertTrue(sw.GATE_FILE.startswith(config_store.DATA_DIR))
        self.assertNotEqual(sw.GATE_FILE, os.path.join(config_store.BASE_DIR, "script_recovery.gate"))
        self.assertTrue(config_store.UI_PROFILE_DIR.startswith(config_store.DATA_DIR))
        self.assertTrue(config_store.PORTAL_PROFILE_DIR.startswith(config_store.DATA_DIR))
        self.assertTrue(config_store.DISCONNECT_LOG_PATH.startswith(config_store.DATA_DIR))
        self.assertNotEqual(os.path.dirname(config_store.UI_PROFILE_DIR), config_store.BASE_DIR)

    def test_v3_uses_shared_data_dir(self):
        portal_ui = _read("watchdog_v3/portal_ui.py")
        self.assertIn("config_store.PORTAL_PROFILE_DIR", portal_ui)
        self.assertIn("config_store.EVIDENCE_DIR", portal_ui)
        watchdog = _read("watchdog_v3/watchdog.py")
        self.assertIn("config_store.CLICK_LOG_PATH", watchdog)
        self.assertIn("config_store.GATE_PATH", watchdog)
        self.assertIn("record_operator_disconnect", watchdog)
        tray = _read("watchdog_v3/tray_app.py")
        self.assertIn("on_toggle_log_disconnects", tray)
        self.assertIn("on_open_project", tray)


class ConfigAndLogTests(unittest.TestCase):
    def setUp(self):
        self._saved = (
            config_store.CONFIG_PATH,
            config_store.DISCONNECT_LOG_PATH,
            config_store.MANUAL_ACTION_MARKER,
        )
        stamp = "%.6f" % time.time()
        config_store.CONFIG_PATH = os.path.join(_TMP, "cfg_%s.json" % stamp)
        config_store.DISCONNECT_LOG_PATH = os.path.join(_TMP, "events_%s.log" % stamp)
        config_store.MANUAL_ACTION_MARKER = os.path.join(_TMP, "manual_%s.json" % stamp)

    def tearDown(self):
        (config_store.CONFIG_PATH,
         config_store.DISCONNECT_LOG_PATH,
         config_store.MANUAL_ACTION_MARKER) = self._saved

    def test_log_option_default_and_persistence(self):
        cfg = config_store.load_settings()
        self.assertTrue(cfg["log_disconnects"])
        saved = config_store.save_settings(
            "student", "secret", "telecom", "auto", "cqjtu-wlan", False
        )
        self.assertFalse(saved["log_disconnects"])
        self.assertFalse(config_store.load_settings()["log_disconnects"])
        pref = config_store.save_preferences(log_disconnects=True)
        self.assertTrue(pref["log_disconnects"])
        self.assertEqual(pref["account"], "student")
        self.assertEqual(pref["password"], "secret")

    def test_operator_disconnect_log_only_when_enabled(self):
        config_store.save_settings("student", "secret", "telecom", "auto", "cqjtu-wlan", True)
        self.assertTrue(config_store.record_operator_disconnect("wired", "10.20.30.40"))
        with open(config_store.DISCONNECT_LOG_PATH, "r", encoding="utf-8") as f:
            text = f.read()
        self.assertIn("运营商主动断开连接", text)
        self.assertIn("有线", text)
        self.assertIn("10.20.30.40", text)
        self.assertTrue(text.startswith("# 运营商主动断线日志"))

        config_store.save_preferences(log_disconnects=False)
        self.assertFalse(config_store.record_operator_disconnect("wifi", "10.0.0.14"))
        with open(config_store.DISCONNECT_LOG_PATH, "r", encoding="utf-8") as f:
            text2 = f.read()
        self.assertEqual(text, text2)
        self.assertFalse(config_store.append_disconnect_event("should not be written"))

    def test_manual_disconnect_marker(self):
        self.assertFalse(config_store.manual_disconnect_recent())
        self.assertTrue(config_store.mark_manual_disconnect("cli-logout"))
        self.assertTrue(config_store.manual_disconnect_recent(180.0))
        self.assertFalse(config_store.manual_disconnect_recent(0.000001))

    def test_log_path_env_override_and_gate_override(self):
        self.assertTrue(sw.LOG_FILE.startswith(_TMP))
        self.assertTrue(sw.GATE_FILE.startswith(config_store.DATA_DIR))
        self.assertNotEqual(sw.LOG_FILE, os.path.join(config_store.BASE_DIR, "script_watchdog.log"))


class WindowsUiSourceTests(unittest.TestCase):
    def test_settings_hints_log_option_and_project_url(self):
        html = modern_ui.PAGE_HTML
        self.assertIn('placeholder="%s"' % ACCOUNT_HINT, html)
        self.assertIn('placeholder="%s"' % PASSWORD_HINT, html)
        self.assertIn("记录运营商断线日志", html)
        self.assertIn("查看断线日志", html)
        self.assertIn(PROJECT_URL, html)
        self.assertIn("/api/open-disconnect-log", html)
        self.assertIn("/api/open-project", html)

    def test_v3_ui_matches_formal_ui(self):
        self.assertEqual(_read("watchdog_script/modern_ui.py"), _read("watchdog_v3/modern_ui.py"))
        self.assertEqual(_read("watchdog_script/config_store.py"), _read("watchdog_v3/config_store.py"))

    def test_login_logout_marks_manual_and_daemon_guards(self):
        sw_src = _read("watchdog_script/script_watchdog.py")
        self.assertIn('mark_manual_disconnect("cli-logout")', sw_src)
        self.assertIn("record_operator_disconnect(link, ip)", sw_src)
        self.assertIn('link in ("wired", "wifi")', sw_src)
        tray_src = _read("watchdog_script/script_tray.py")
        self.assertIn("记录运营商断线日志", tray_src)
        self.assertIn("项目地址（GitHub）", tray_src)


class LinuxCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import subprocess
        cls.tmp = tempfile.mkdtemp(prefix="cqjtu_linux_")
        cls.script = os.path.join(ROOT, "linux_app", "cqjtu-net-watchdog.py")
        env = dict(os.environ)
        env["CQJTU_WATCHDOG_CONFIG_DIR"] = os.path.join(cls.tmp, "config")
        env["CQJTU_WATCHDOG_STATE_DIR"] = os.path.join(cls.tmp, "state")
        cls.env = env
        cls.subprocess = subprocess

    def run_cli(self, *args):
        res = self.subprocess.run(
            [sys.executable, self.script] + list(args),
            env=self.env, stdout=self.subprocess.PIPE, stderr=self.subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        return res.returncode, res.stdout or ""

    def test_about_and_help_contain_project_url_and_version(self):
        rc, out = self.run_cli("about")
        self.assertEqual(rc, 0, out)
        self.assertIn(PROJECT_URL, out)
        self.assertIn("2.4", out)
        rc, out = self.run_cli("--help")
        self.assertEqual(rc, 0, out)
        self.assertIn("about", out)
        self.assertIn("logs", out)
        self.assertIn("--version", out)

    def test_linux_config_and_disconnect_log(self):
        spec = importlib.util.spec_from_file_location("linux_watchdog_v24", self.script)
        mod = importlib.util.module_from_spec(spec)
        old_env = {}
        keys = ["CQJTU_WATCHDOG_CONFIG_DIR", "CQJTU_WATCHDOG_STATE_DIR"]
        for k in keys:
            old_env[k] = os.environ.get(k)
            os.environ[k] = self.env[k]
        try:
            spec.loader.exec_module(mod)
            self.assertEqual(mod.VERSION, "2.4")
            self.assertTrue(mod.load_config()["log_disconnects"])
            cfg = mod.save_config("student", "secret", "telecom", "auto", "cqjtu-wlan", False)
            self.assertFalse(cfg["log_disconnects"])
            self.assertFalse(mod.record_operator_disconnect("wired", "10.20.30.40"))
            cfg = mod.save_config("student", "secret", "telecom", "auto", "cqjtu-wlan", True)
            self.assertTrue(mod.record_operator_disconnect("wifi", "10.0.0.14"))
            text = mod.DISCONNECT_LOG_FILE.read_text(encoding="utf-8")
            self.assertIn("运营商主动断开连接", text)
            self.assertIn("无线", text)
            self.assertTrue(mod.mark_manual_disconnect("test"))
            self.assertTrue(mod.manual_disconnect_recent(180.0))
            self.assertTrue(mod.PROJECT_URL == PROJECT_URL)
            src = _read("linux_app/cqjtu-net-watchdog.py")
            self.assertIn("教工号或学号", src)
            self.assertIn("初始密码为身份证后6位", src)
        finally:
            for k in keys:
                if old_env[k] is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = old_env[k]


class AndroidIosSourceTests(unittest.TestCase):
    def test_android_hints_log_option_and_project(self):
        html = _read("android_app/assets/www/index.html")
        js = _read("android_app/assets/www/app.js")
        self.assertIn('placeholder="%s"' % ACCOUNT_HINT, html)
        self.assertIn('placeholder="%s"' % PASSWORD_HINT, html)
        self.assertIn("记录运营商断线日志", html)
        self.assertIn(PROJECT_URL, html)
        self.assertIn("btnLog", html)
        self.assertIn("btnProject", html)
        self.assertIn("logDisconnects", js)
        self.assertIn("showDisconnectLog", js)
        self.assertIn("openProject", js)
        main = _read("android_app/java/com/cqjtu/campusnet/MainActivity.java")
        self.assertIn("showDisconnectLog", main)
        self.assertIn("openProject", main)
        self.assertIn("markManualDisconnect", main)
        service = _read("android_app/java/com/cqjtu/campusnet/WatchdogService.java")
        self.assertIn("appendOperatorDisconnect", service)
        self.assertIn("noteOfflineTransition", service)
        self.assertIn("resetDisconnectTracking", service)
        self.assertTrue(os.path.exists(os.path.join(
            ROOT, "android_app", "java", "com", "cqjtu", "campusnet", "DisconnectLog.java")))
        manifest = _read("android_app/AndroidManifest.xml")
        self.assertIn('android:versionName="2.4"', manifest)
        self.assertIn('android:versionCode="6"', manifest)

    def test_ios_hints_log_option_and_project(self):
        view = _read("ios_app/CQJTUWatchdog/ContentView.swift")
        model = _read("ios_app/CQJTUWatchdog/WatchdogModel.swift")
        self.assertIn('TextField("%s"' % ACCOUNT_HINT, view)
        self.assertIn('SecureField("%s"' % PASSWORD_HINT, view)
        self.assertIn("记录运营商断线日志", view)
        self.assertIn("查看断线日志", view)
        self.assertIn("WatchdogModel.projectURL", view)
        self.assertIn(PROJECT_URL, model)
        self.assertIn("recordOperatorDisconnectIfNeeded", model)
        self.assertIn("logDisconnects", model)
        self.assertIn("noteManualPortalOpen", view)
        self.assertIn('MARKETING_VERSION: "2.4"', _read("ios_app/project.yml"))
        self.assertIn("<string>2.4</string>", _read("ios_app/CQJTUWatchdog/Info.plist"))


if __name__ == "__main__":
    unittest.main(verbosity=0)