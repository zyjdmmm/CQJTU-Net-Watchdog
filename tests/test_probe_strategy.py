# -*- coding: utf-8 -*-
"""Offline checks for the v2.6 lightweight 204 probe + debounce strategy."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as f:
        return f.read()


class ProbeStrategySourceTests(unittest.TestCase):
    def test_windows_python_core_uses_light_probe_and_confirmation(self):
        net = _read("watchdog_script/network_utils.py")
        sw = _read("watchdog_script/script_watchdog.py")
        for token in [
            "def probe_online_light(",
            "def baidu_reachable(",
            "def check_online_resilient(",
            "def verify_online_after_login(",
            "ONLINE_CONFIRM_DELAY = 0.6",
            "LIGHT_PROBE_TIMEOUT = 2.0",
            "Accept-Encoding\": \"identity\"",
        ]:
            self.assertIn(token, net)
        self.assertIn("net.check_online_resilient", sw)
        self.assertIn("net.verify_online_after_login", sw)
        self.assertEqual(net, _read("watchdog_v3/network_utils.py"))

    def test_click_fallback_uses_shared_strategy(self):
        portal_ui = _read("watchdog_v3/portal_ui.py")
        self.assertIn("net.check_online_resilient", portal_ui)

    def test_linux_uses_light_probe_and_verify(self):
        src = _read("linux_app/cqjtu-net-watchdog.py")
        for token in [
            "def probe_online_light(",
            "def baidu_reachable(",
            "def verify_online_after_login(",
            "POST_LOGIN_VERIFY_TIMEOUT = 4.5",
            "verify_online_after_login(verify_for)",
            "Accept-Encoding\": \"identity\"",
        ]:
            self.assertIn(token, src)
        self.assertNotIn("SUCCESS - baidu reachable", src)

    def test_android_uses_light_probe_and_verify(self):
        src = _read("android_app/java/com/cqjtu/campusnet/PortalClient.java")
        service = _read("android_app/java/com/cqjtu/campusnet/WatchdogService.java")
        for token in [
            "public static LightProbe probeOnlineLight(",
            "public static boolean isOnline(",
            "public static boolean verifyOnlineAfterLogin(",
            "if (first.portal && second.portal) return false;",
            "Thread.sleep(600L)",
        ]:
            self.assertIn(token, src)
        self.assertIn("PortalClient.isOnline(wifi)", service)
        self.assertIn("PortalClient.verifyOnlineAfterLogin(wifi, verifyFor)", service)
        self.assertNotIn("百度可达", service)
        self.assertNotIn("isBaiduReachable(wifi)", service)

    def test_swift_platforms_use_light_probe_and_verify(self):
        for rel in [
            "ios_app/CQJTUWatchdog/PortalClient.swift",
            "macos_app/Sources/CQJTUWatchdog/PortalClient.swift",
        ]:
            src = _read(rel)
            for token in [
                "struct LightProbe",
                "static func probeOnlineLight(",
                "static func checkBaiduOnline(",
                "static func verifyOnlineAfterLogin(",
                "if first.portal && second.portal { return false }",
                "let lightSession: URLSession",
                "onlineConfirmDelay: UInt64 = 600_000_000",
            ]:
                self.assertIn(token, src, rel)
            self.assertIn("await verifyOnlineAfterLogin(timeout: verifyFor)", src)

    def test_harmony_uses_light_probe_and_verify(self):
        src = _read("harmony_app/entry/src/main/ets/service/PortalClient.ets")
        for token in [
            "export interface LightProbe",
            "static async probeOnlineLight()",
            "static async checkBaiduOnline()",
            "static async verifyOnlineAfterLogin(timeoutMs: number)",
            "if (first.portal && second.portal)",
            "private static getLightSession()",
            "connectMs: 1800",
        ]:
            self.assertIn(token, src)
        self.assertIn("PortalClient.verifyOnlineAfterLogin(verifyFor)", src)


if __name__ == "__main__":
    unittest.main(verbosity=0)