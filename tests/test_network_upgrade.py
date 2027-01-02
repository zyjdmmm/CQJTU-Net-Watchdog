# -*- coding: utf-8 -*-
"""Offline unit tests for the Windows network/portal upgrade (stdlib unittest)."""
import os
import sys
import tempfile
import time
import unittest

_REAL_SLEEP = time.sleep
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_DIR = os.path.join(ROOT, "watchdog_script")
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

_TMP_DIR = tempfile.mkdtemp(prefix="cqjtu_test_")
os.environ.setdefault("CAMPUS_SETTINGS_PATH", os.path.join(_TMP_DIR, "campus_settings.json"))
os.environ.setdefault("CAMPUS_SCRIPT_LOG", os.path.join(_TMP_DIR, "script_watchdog.log"))

import config_store  # noqa: E402
import network_utils as net  # noqa: E402
import script_watchdog as sw  # noqa: E402


class AdapterTests(unittest.TestCase):
    def test_ip_filters(self):
        self.assertFalse(net.is_usable_lan_ip("127.0.0.1"))
        self.assertFalse(net.is_usable_lan_ip("169.254.10.20"))
        self.assertFalse(net.is_usable_lan_ip("198.18.0.1"))
        self.assertFalse(net.is_usable_lan_ip("198.19.255.1"))
        self.assertTrue(net.is_usable_lan_ip("10.0.0.14"))
        self.assertTrue(net.is_usable_lan_ip("172.30.20.5"))
        self.assertTrue(net.is_usable_lan_ip("192.168.1.8"))

    def test_virtual_descriptions_filtered(self):
        for desc in (
            "VMware Virtual Ethernet Adapter for VMnet8",
            "Hyper-V Virtual Ethernet Adapter",
            "Clash TUN",
            "WireGuard Tunnel",
            "Meta",
            "Microsoft Wi-Fi Direct Virtual Adapter",
        ):
            self.assertTrue(net._is_virtual_description(desc), desc)
        self.assertFalse(net._is_virtual_description("Realtek Gaming 2.5GbE Family Controller"))
        self.assertFalse(net._is_virtual_description("Intel(R) Wi-Fi 6 AX201 160MHz"))

    def _adapters(self):
        return [
            {"description": "Realtek Gaming 2.5GbE", "if_type": 6, "kind": "wired",
             "ip": "10.10.1.20", "gateway": "10.10.1.1", "ips": ["10.10.1.20"]},
            {"description": "Intel Wi-Fi 6", "if_type": 71, "kind": "wifi",
             "ip": "10.0.0.14", "gateway": "10.20.255.254", "ips": ["10.0.0.14"]},
        ]

    def test_auto_prefers_wired(self):
        ctx = net.resolve_network({"network_mode": "auto"}, adapters=self._adapters())
        self.assertEqual(ctx["link"], "wired")
        self.assertEqual(ctx["ip"], "10.10.1.20")
        self.assertEqual(ctx["wifi_ip"], "10.0.0.14")

    def test_wired_only(self):
        adapters = [self._adapters()[1]]  # wifi only
        ctx = net.resolve_network({"network_mode": "wired"}, adapters=adapters)
        self.assertEqual(ctx["link"], "none")
        self.assertEqual(ctx["ip"], "")
        # auto falls back to wifi only when no valid wired IP exists
        ctx_auto = net.resolve_network({"network_mode": "auto"}, adapters=adapters)
        self.assertEqual(ctx_auto["link"], "wifi")
        self.assertEqual(ctx_auto["ip"], "10.0.0.14")

    def test_wifi_only(self):
        ctx = net.resolve_network({"network_mode": "wifi"}, adapters=self._adapters())
        self.assertEqual(ctx["link"], "wifi")
        self.assertEqual(ctx["ip"], "10.0.0.14")
        self.assertIn("Realtek", net.resolve_network({"network_mode": "wired"}, adapters=self._adapters())["adapter"])


class WlanParserTests(unittest.TestCase):
    def test_english_connected(self):
        text = """There is 1 interface on the system:

    Name                   : Wi-Fi
    Description            : Intel(R) Wi-Fi 6
    State                  : connected
    SSID                   : cqjtu-wlan
    BSSID                  : aa:bb:cc:dd:ee:ff
    Radio status           : Hardware On
                             Software On
"""
        blocks = net.parse_wlan_interfaces(text)
        self.assertEqual(len(blocks), 1)
        b = blocks[0]
        self.assertEqual(b["name"], "Wi-Fi")
        self.assertTrue(b["connected"])
        self.assertEqual(b["ssid"], "cqjtu-wlan")
        self.assertFalse(b["radio_off"])
        self.assertFalse(b["software_off"])
        self.assertFalse(b["hardware_off"])

    def test_english_software_off(self):
        text = """There is 1 interface on the system:
    Name                   : Wi-Fi
    State                  : disconnected
    Radio status           : Hardware On
                             Software Off
"""
        b = net.parse_wlan_interfaces(text)[0]
        self.assertTrue(b["software_off"])
        self.assertFalse(b["hardware_off"])
        self.assertTrue(b["radio_off"])

    def test_chinese_hardware_off(self):
        text = """系统中有 1 个接口:
    名称                   : WLAN
    状态                   : 已断开
    无线电状态             : 硬件 关闭
                             软件 开
"""
        blocks = net.parse_wlan_interfaces(text)
        self.assertEqual(len(blocks), 1, blocks)
        b = blocks[0]
        self.assertEqual(b["name"], "WLAN")
        self.assertFalse(b["connected"])
        self.assertTrue(b["hardware_off"])
        self.assertFalse(b["software_off"])
        self.assertTrue(b["radio_off"])

    def test_chinese_software_off(self):
        text = """系统中有 1 个接口:
    名称                   : WLAN
    状态                   : 已连接
    SSID                   : cqjtu-wlan
    无线电状态             : 硬件 开
                             软件 关闭
"""
        b = net.parse_wlan_interfaces(text)[0]
        self.assertTrue(b["software_off"])
        self.assertFalse(b["hardware_off"])
        self.assertTrue(b["connected"])

    def test_radio_off_skips_netsh_connect_immediately(self):
        interface = {
            "name": "WLAN", "state": "disconnected", "ssid": "",
            "connected": False, "software_off": True, "hardware_off": False,
            "radio_off": True, "has_radio_info": True,
        }
        logs = []
        with mock.patch.object(
            net, "query_wlan_interfaces",
            return_value={"ok": True, "rc": 0, "raw": "", "interfaces": [interface], "error": ""},
        ), mock.patch.object(net, "run_command", side_effect=AssertionError("netsh must not run")):
            ok, detail = net.ensure_wlan_connected(
                {"ssid": "cqjtu-wlan"},
                logger_info=logs.append,
                logger_warn=logs.append,
            )
        self.assertFalse(ok)
        self.assertIn("radio off", detail)
        self.assertIn("software_off=True", detail)
        self.assertTrue(any("skipping netsh wlan connect" in m for m in logs), logs)


class PortalContextTests(unittest.TestCase):
    def test_extract_from_redirect_location(self):
        loc = (
            "http://172.19.7.17/a79.htm?wlanuserip=10.0.0.14"
            "&wlanacip=172.30.21.9&wlanacname=Ruijie_Ac_New_01"
        )
        ctx = net.extract_portal_context(loc, "")
        self.assertEqual(ctx["ac_ip"], "172.30.21.9")
        self.assertEqual(ctx["ac_name"], "Ruijie_Ac_New_01")
        self.assertEqual(ctx["user_ip"], "10.0.0.14")
        self.assertEqual(ctx["source"], "location")

    def test_extract_from_encoded_body_and_inputs_amp(self):
        body = (
            "<script>location.href='http://172.19.7.17/a79.htm?wlanuserip%3D10.1.2.3%26"
            "wlanacip%3D172.30.99.1%26wlanacname%3DAC_Test%26'</script>"
            '<input name="wlanacip" value="172.30.88.8">'
        )
        ctx = net.extract_portal_context("", body)
        self.assertEqual(ctx["ac_ip"], "172.30.99.1")
        self.assertEqual(ctx["ac_name"], "AC_Test")
        self.assertEqual(ctx["user_ip"], "10.1.2.3")
        self.assertEqual(ctx["source"], "body")

    def test_extract_hidden_inputs(self):
        body = (
            '<input name="wlanacip" value="172.30.88.8">'
            '<input name="wlanacname" value="AC_Hidden">'
            '<input name="wlanuserip" value="10.4.5.6">'
        )
        ctx = net.extract_portal_context("", body)
        self.assertEqual(ctx["ac_ip"], "172.30.88.8")
        self.assertEqual(ctx["ac_name"], "AC_Hidden")
        self.assertEqual(ctx["user_ip"], "10.4.5.6")
        self.assertEqual(ctx["source"], "body")

    def test_candidates_order_wired_vs_wireless(self):
        # Manual AC overrides are no longer accepted from user settings.
        settings = {"ac_ip": "172.30.1.2", "ac_name": "Manual_AC"}
        portal = {"ac_ip": "172.30.21.9", "ac_name": "Dynamic_AC"}
        wired = net.build_ac_candidates(settings, portal, wireless=False)
        self.assertEqual(
            [(ip, name) for ip, name, _src in wired],
            [
                ("172.30.21.9", "Dynamic_AC"),
                ("", ""),
            ],
        )
        self.assertEqual(wired[0][2], "portal")
        self.assertEqual(wired[1][2], "empty")
        # wired must never include the legacy Wi-Fi AC fallback
        self.assertNotIn((net.LEGACY_WIFI_AC_IP, net.LEGACY_WIFI_AC_NAME), [(a, b) for a, b, _ in wired])

        wifi = net.build_ac_candidates(settings, portal, wireless=True)
        self.assertEqual(
            [(ip, name) for ip, name, _src in wifi],
            [
                ("172.30.21.9", "Dynamic_AC"),
                ("", ""),
                (net.LEGACY_WIFI_AC_IP, net.LEGACY_WIFI_AC_NAME),
            ],
        )
        self.assertEqual(wifi[-1][2], "legacy_wifi")

    def test_candidates_dedupe_and_no_manual(self):
        portal = {"ac_ip": net.LEGACY_WIFI_AC_IP, "ac_name": net.LEGACY_WIFI_AC_NAME}
        cands = net.build_ac_candidates({}, portal, wireless=True)
        self.assertEqual(len(cands), 2)  # portal == legacy is deduped; empty remains
        self.assertEqual([c[2] for c in cands], ["portal", "empty"])

    def test_http_fetch_uses_empty_proxy_handler(self):
        captured = {}

        class FakeOpener(object):
            def open(self, req, timeout=None):
                raise urllib.error.URLError("fake stop")

        def fake_build(*handlers):
            captured["handlers"] = handlers
            return FakeOpener()

        with mock.patch("urllib.request.build_opener", fake_build):
            res = net.http_fetch("http://172.19.7.17/", timeout=1.0)
        self.assertEqual(res["status"], 0)
        proxy_handlers = [h for h in captured["handlers"] if isinstance(h, urllib.request.ProxyHandler)]
        self.assertTrue(proxy_handlers)
        self.assertEqual(proxy_handlers[0].proxies, {})

    def test_http_fetch_reuses_cached_opener(self):
        calls = []

        class FakeOpener(object):
            def open(self, req, timeout=None):
                raise urllib.error.URLError("fake stop")

        def fake_build(*handlers):
            calls.append(handlers)
            return FakeOpener()

        with mock.patch("urllib.request.build_opener", fake_build), \
                mock.patch.dict(net._HTTP_OPENER_CACHE, {}, clear=True):
            first = net.http_fetch("http://172.19.7.17/", timeout=1.0)
            second = net.http_fetch("http://172.19.7.17/", timeout=1.0)
        self.assertEqual(first["status"], 0)
        self.assertEqual(second["status"], 0)
        self.assertEqual(len(calls), 1)
        self.assertTrue(
            [h for h in calls[0] if isinstance(h, urllib.request.ProxyHandler)]
        )

    @unittest.skipUnless(os.name == "nt", "Windows IP Helper API only")
    def test_adapter_api_structs_cached(self):
        self.assertIs(net._get_adapter_api(), net._get_adapter_api())

    def test_prepare_network_auto_wired_skips_wlan_even_without_netsh(self):
        wired_ctx = {
            "mode": "auto", "link": "wired", "ip": "10.20.30.40", "wired_ip": "10.20.30.40",
            "wifi_ip": "", "adapter": "Realtek Ethernet", "wired_adapter": "Realtek Ethernet",
        }
        logs = []
        with mock.patch.object(net, "resolve_network", return_value=wired_ctx), \
                mock.patch.object(net, "query_wlan_interfaces", side_effect=AssertionError("netsh must not run")), \
                mock.patch.object(net, "ensure_wlan_connected", side_effect=AssertionError("wlan must not connect")):
            ctx = net.prepare_network({"network_mode": "auto"}, logger_info=logs.append)
        self.assertEqual(ctx["link"], "wired")
        self.assertTrue(any("skipping WLAN connect" in m for m in logs), logs)

    def test_prepare_network_wired_mode_never_touches_wlan(self):
        empty_ctx = {
            "mode": "wired", "link": "none", "ip": "", "wired_ip": "",
            "wifi_ip": "10.0.0.14", "adapter": "", "wired_adapter": "",
        }
        logs = []
        with mock.patch.object(net, "resolve_network", return_value=empty_ctx), \
                mock.patch.object(net, "query_wlan_interfaces", side_effect=AssertionError("netsh must not run")):
            ctx = net.prepare_network({"network_mode": "wired"}, logger_info=logs.append, logger_warn=logs.append)
        self.assertEqual(ctx["link"], "none")
        self.assertTrue(any("WLAN connect skipped" in m for m in logs), logs)

    def test_prepare_network_auto_portal_reachable_skips_wlan(self):
        wifi_ctx = {
            "mode": "auto", "link": "wifi", "ip": "10.0.0.14", "wired_ip": "",
            "wifi_ip": "10.0.0.14", "adapter": "Wi-Fi", "wired_adapter": "",
        }
        logs = []
        iface = {"name": "WLAN", "connected": False, "ssid": "", "radio_off": True}
        with mock.patch.object(net, "resolve_network", return_value=wifi_ctx), \
                mock.patch.object(net, "query_wlan_interfaces", return_value={"ok": True, "interfaces": [iface]}), \
                mock.patch.object(net, "portal_reachable", return_value=(True, {"status": 200})), \
                mock.patch.object(net, "ensure_wlan_connected", side_effect=AssertionError("must skip")):
            ctx = net.prepare_network({"network_mode": "auto"}, logger_info=logs.append)
        self.assertEqual(ctx["ip"], "10.0.0.14")
        self.assertTrue(any("skipping netsh wlan connect" in m for m in logs), logs)


class ChkstatusTests(unittest.TestCase):
    def test_parse_online(self):
        body = (
            'dr1001({"result":1,"time":19,"flow":106586,"v4ip":"10.0.0.14",'
            '"uid":"620000000001@cmcc","oltime":4294967295})'
        )
        p = net.parse_chkstatus_body(body)
        self.assertTrue(p["parsed"])
        self.assertTrue(p["online"])
        self.assertEqual(p["ip"], "10.0.0.14")
        self.assertEqual(p["account"], "620000000001@cmcc")
        self.assertEqual(p["used_flow"], 106586)
        self.assertEqual(p["online_seconds"], 19)

    def test_parse_offline(self):
        p = net.parse_chkstatus_body('dr1001({"result":0,"v4ip":"","uid":""})')
        self.assertTrue(p["parsed"])
        self.assertFalse(p["online"])

    def test_parse_bad(self):
        p = net.parse_chkstatus_body("not json")
        self.assertFalse(p["parsed"])
        self.assertFalse(p["online"])


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self._old_path = config_store.CONFIG_PATH
        self._path = os.path.join(_TMP_DIR, "cfg_%f.json" % time.time())
        config_store.CONFIG_PATH = self._path

    def tearDown(self):
        config_store.CONFIG_PATH = self._old_path

    def test_defaults_and_save_preferences(self):
        cfg = config_store.load_settings()
        self.assertEqual(cfg["network_mode"], "auto")
        self.assertEqual(cfg["ssid"], "cqjtu-wlan")
        self.assertNotIn("ac_ip", cfg)
        self.assertNotIn("ac_name", cfg)
        saved = config_store.save_settings("student", "secret", "cmcc", "wired", "my-ssid")
        self.assertEqual(saved["network_mode"], "auto")
        self.assertEqual(saved["ssid"], "my-ssid")
        loaded = config_store.load_settings()
        self.assertEqual(loaded["account"], "student")
        self.assertEqual(loaded["password"], "secret")
        self.assertEqual(loaded["isp"], "cmcc")
        self.assertNotIn("ac_ip", loaded)
        self.assertNotIn("ac_name", loaded)
        # tray preference change must preserve credentials
        pref = config_store.save_preferences(network_mode="wifi")
        self.assertEqual(pref["account"], "student")
        self.assertEqual(pref["password"], "secret")
        self.assertEqual(pref["network_mode"], "auto")
        self.assertNotIn("ac_ip", pref)


class ScriptLoginFlowTests(unittest.TestCase):
    def setUp(self):
        self._old_path = config_store.CONFIG_PATH
        config_store.CONFIG_PATH = os.path.join(_TMP_DIR, "cfg_login.json")
        config_store.save_settings("student", "secret", "cmcc", "auto", "cqjtu-wlan")
        self.settings = config_store.load_settings()
        self._old_wait = sw.CANDIDATE_VERIFY_WAIT
        sw.CANDIDATE_VERIFY_WAIT = 0.03
        self._old_login_wait = sw.LOGIN_WAIT
        sw.LOGIN_WAIT = 2.0

    def tearDown(self):
        config_store.CONFIG_PATH = self._old_path
        sw.CANDIDATE_VERIFY_WAIT = self._old_wait
        sw.LOGIN_WAIT = self._old_login_wait

    def test_build_login_url_has_no_hardcoded_ac_and_all_isp_suffixes(self):
        expected = {"telecom": "@telecom", "cmcc": "@cmcc", "unicom": "@unicom", "campus": ""}
        for isp, suffix in expected.items():
            cfg = dict(self.settings, isp=isp)
            url = sw.build_login_url("10.1.2.3", "", "", cfg)
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query, keep_blank_values=True)
            self.assertEqual(q["wlan_user_ip"], ["10.1.2.3"])
            self.assertEqual(q["wlan_ac_ip"], [""])
            self.assertEqual(q["wlan_ac_name"], [""])
            self.assertEqual(q["user_account"], [",0,student" + suffix])
            self.assertNotIn("172.30.20.254", url)
            self.assertNotIn("Ruijie_Ac_e7b008", url)

    def test_wired_flow_tries_dynamic_then_empty_and_never_legacy(self):
        portal_ctx = {"ac_ip": "172.30.21.9", "ac_name": "AC_New", "user_ip": "", "source": "location"}
        net_ctx = {"mode": "auto", "link": "wired", "ip": "10.20.30.40"}
        tried = []
        state = {"login_calls": 0}

        def fake_login_once(ip, ac_ip="", ac_name="", settings=None, source=""):
            tried.append((ac_ip, ac_name, source))
            state["login_calls"] += 1
            return {"http_status": 200, "result": 1, "msg": "", "conflict": False, "ok_http": True}

        def fake_verify_after_login(timeout_seconds=4.5):
            return state["login_calls"] >= 2  # first AC candidate fails real-world check

        with mock.patch.object(sw, "login_once", side_effect=fake_login_once), \
                mock.patch.object(sw, "verify_online_after_login", side_effect=fake_verify_after_login), \
                mock.patch.object(sw, "check_online") as fake_check_online, \
                mock.patch.object(sw, "script_logout") as fake_logout, \
                mock.patch.object(sw.time, "sleep", lambda s: _REAL_SLEEP(0.001)):
            ok = sw.attempt_login(self.settings, net_ctx, portal_ctx=portal_ctx)
        self.assertTrue(ok)
        fake_check_online.assert_not_called()
        self.assertEqual(
            tried,
            [("172.30.21.9", "AC_New", "portal"), ("", "", "empty")],
        )
        fake_logout.assert_not_called()

    def test_fake_online_logs_out_before_login(self):
        portal_ctx = {"ac_ip": "172.30.21.9", "ac_name": "AC_New", "user_ip": ""}
        net_ctx = {"mode": "auto", "link": "wired", "ip": "10.20.30.40"}
        order = []

        def fake_login_once(*args, **kwargs):
            order.append("login")
            return {"http_status": 200, "result": 1, "msg": "", "conflict": False, "ok_http": True}

        def fake_logout(*args, **kwargs):
            order.append("logout")
            return True

        def fake_check_online(timeout=5.0):
            return "login" in order

        def fake_verify_after_login(timeout_seconds=4.5):
            return "login" in order

        with mock.patch.object(sw, "prepare_network", return_value=net_ctx), \
                mock.patch.object(sw, "get_network_context", return_value=net_ctx), \
                mock.patch.object(sw.net, "query_chkstatus", return_value={"parsed": True, "online": True}), \
                mock.patch.object(sw.net, "probe_portal_context", return_value=portal_ctx), \
                mock.patch.object(sw, "script_logout", side_effect=fake_logout), \
                mock.patch.object(sw, "login_once", side_effect=fake_login_once), \
                mock.patch.object(sw, "check_online", side_effect=fake_check_online), \
                mock.patch.object(sw, "verify_online_after_login", side_effect=fake_verify_after_login), \
                mock.patch.object(sw.time, "sleep", lambda s: _REAL_SLEEP(0.001)):
            ok = sw.recover_script()
        self.assertTrue(ok)
        self.assertEqual(order[:2], ["logout", "login"])

    def test_portal_offline_direct_login_without_logout(self):
        portal_ctx = {"ac_ip": "172.30.21.9", "ac_name": "AC_New", "user_ip": ""}
        net_ctx = {"mode": "auto", "link": "wired", "ip": "10.20.30.40"}
        order = []

        def fake_login_once(*args, **kwargs):
            order.append("login")
            return {"http_status": 200, "result": 1, "msg": "", "conflict": False, "ok_http": True}

        with mock.patch.object(sw, "prepare_network", return_value=net_ctx), \
                mock.patch.object(sw, "get_network_context", return_value=net_ctx), \
                mock.patch.object(sw.net, "query_chkstatus", return_value={"parsed": True, "online": False}), \
                mock.patch.object(sw.net, "probe_portal_context", return_value=portal_ctx), \
                mock.patch.object(sw, "script_logout") as fake_logout, \
                mock.patch.object(sw, "login_once", side_effect=fake_login_once), \
                mock.patch.object(sw, "check_online", side_effect=lambda timeout=5.0: "login" in order), \
                mock.patch.object(sw, "verify_online_after_login", side_effect=lambda timeout_seconds=4.5: "login" in order), \
                mock.patch.object(sw.time, "sleep", lambda s: _REAL_SLEEP(0.001)):
            ok = sw.recover_script()
        self.assertTrue(ok)
        self.assertEqual(order, ["login"])
        fake_logout.assert_not_called()

    def test_session_conflict_logs_out_once_and_retries_same_candidate(self):
        portal_ctx = {"ac_ip": "172.30.21.9", "ac_name": "AC_New", "user_ip": ""}
        net_ctx = {"mode": "auto", "link": "wired", "ip": "10.20.30.40"}
        state = {"logins": 0, "logouts": 0}
        tried = []

        def fake_login_once(ip, ac_ip="", ac_name="", settings=None, source=""):
            state["logins"] += 1
            tried.append((ac_ip, ac_name, source))
            if state["logins"] == 1:
                return {"http_status": 200, "result": 0, "msg": "该账号已在线", "conflict": True, "ok_http": True}
            return {"http_status": 200, "result": 1, "msg": "", "conflict": False, "ok_http": True}

        def fake_logout(*args, **kwargs):
            state["logouts"] += 1
            return True

        with mock.patch.object(sw, "prepare_network", return_value=net_ctx), \
                mock.patch.object(sw, "get_network_context", return_value=net_ctx), \
                mock.patch.object(sw.net, "query_chkstatus", return_value={"parsed": True, "online": False}), \
                mock.patch.object(sw.net, "probe_portal_context", return_value=portal_ctx), \
                mock.patch.object(sw, "script_logout", side_effect=fake_logout), \
                mock.patch.object(sw, "login_once", side_effect=fake_login_once), \
                mock.patch.object(sw, "check_online", side_effect=lambda timeout=5.0: state["logins"] >= 2), \
                mock.patch.object(sw, "verify_online_after_login", side_effect=lambda timeout_seconds=4.5: state["logins"] >= 2), \
                mock.patch.object(sw.time, "sleep", lambda s: _REAL_SLEEP(0.001)):
            ok = sw.recover_script()
        self.assertTrue(ok)
        self.assertEqual(state["logouts"], 1)
        self.assertEqual(state["logins"], 2)
        self.assertEqual(tried[0], tried[1])
        self.assertEqual(tried[0][2], "portal")


class OnlineProbeStrategyTests(unittest.TestCase):
    def test_probe_light_classifies_204_and_portal_redirect(self):
        with mock.patch.object(net, "probe_generate_204", return_value={
                "status": 204, "location": "", "body": "", "error": ""}):
            ok = net.probe_online_light()
        self.assertTrue(ok["online"])
        self.assertFalse(ok["portal"])

        with mock.patch.object(net, "probe_generate_204", return_value={
                "status": 302,
                "location": "http://172.19.7.17/a79.htm?wlanacip=10.1.1.1&wlanacname=AC_New",
                "body": "", "error": ""}):
            portal = net.probe_online_light()
        self.assertFalse(portal["online"])
        self.assertTrue(portal["portal"])

        with mock.patch.object(net, "probe_generate_204", return_value={
                "status": 0, "location": "", "body": "", "error": "timeout"}):
            timeout = net.probe_online_light()
        self.assertFalse(timeout["online"])
        self.assertFalse(timeout["portal"])

    def test_single_transient_failure_is_debounced_without_baidu(self):
        sleeps = []
        responses = [
            {"online": False, "portal": False, "status": 0},
            {"online": True, "portal": False, "status": 204},
        ]
        with mock.patch.object(net, "probe_online_light", side_effect=responses), \
                mock.patch.object(net, "baidu_reachable") as baidu:
            ok = net.check_online_resilient(sleep_fn=sleeps.append)
        self.assertTrue(ok)
        self.assertEqual(sleeps, [net.ONLINE_CONFIRM_DELAY])
        baidu.assert_not_called()

    def test_two_portal_intercepts_offline_without_baidu(self):
        portal = {"online": False, "portal": True, "status": 302}
        sleeps = []
        with mock.patch.object(net, "probe_online_light", return_value=portal), \
                mock.patch.object(net, "baidu_reachable") as baidu:
            ok = net.check_online_resilient(sleep_fn=sleeps.append)
        self.assertFalse(ok)
        self.assertEqual(sleeps, [net.ONLINE_CONFIRM_DELAY])
        baidu.assert_not_called()

    def test_ambiguous_failure_falls_back_to_baidu(self):
        err = {"online": False, "portal": False, "status": 0}
        with mock.patch.object(net, "probe_online_light", return_value=err), \
                mock.patch.object(net, "baidu_reachable", return_value=True) as baidu:
            ok = net.check_online_resilient(sleep_fn=lambda s: None)
        self.assertTrue(ok)
        baidu.assert_called_once()

    def test_verify_after_login_uses_204_without_baidu(self):
        clock = {"t": 0.0}
        sleeps = []
        responses = [
            {"online": False, "portal": True, "status": 302},
            {"online": False, "portal": True, "status": 302},
            {"online": True, "portal": False, "status": 204},
        ]

        def fake_time():
            return clock["t"]

        def fake_sleep(sec):
            sleeps.append(sec)
            clock["t"] += sec

        with mock.patch.object(net, "probe_online_light", side_effect=responses), \
                mock.patch.object(net, "baidu_reachable") as baidu, \
                mock.patch.object(net.time, "time", side_effect=fake_time):
            ok = net.verify_online_after_login(timeout_seconds=3.0, sleep_fn=fake_sleep)
        self.assertTrue(ok)
        self.assertEqual(len(sleeps), 2)
        baidu.assert_not_called()

    def test_verify_after_login_never_hits_baidu_on_portal_intercepts(self):
        clock = {"t": 0.0}

        def fake_time():
            return clock["t"]

        def fake_sleep(sec):
            clock["t"] += sec

        portal = {"online": False, "portal": True, "status": 302}
        with mock.patch.object(net, "probe_online_light", return_value=portal), \
                mock.patch.object(net, "baidu_reachable") as baidu, \
                mock.patch.object(net.time, "time", side_effect=fake_time):
            ok = net.verify_online_after_login(timeout_seconds=3.0, sleep_fn=fake_sleep)
        self.assertFalse(ok)
        baidu.assert_not_called()

    def test_verify_after_login_falls_back_to_baidu_after_nonportal_failures(self):
        clock = {"t": 0.0}

        def fake_time():
            return clock["t"]

        def fake_sleep(sec):
            clock["t"] += sec

        err = {"online": False, "portal": False, "status": 0}
        with mock.patch.object(net, "probe_online_light", return_value=err), \
                mock.patch.object(net, "baidu_reachable", return_value=True) as baidu, \
                mock.patch.object(net.time, "time", side_effect=fake_time):
            ok = net.verify_online_after_login(timeout_seconds=3.0, sleep_fn=fake_sleep)
        self.assertTrue(ok)
        baidu.assert_called_once()

    def test_wrapper_check_online_delegates_to_resilient_strategy(self):
        with mock.patch.object(net, "check_online_resilient", return_value=True) as resilient:
            self.assertTrue(sw.check_online(timeout=5.0))
        self.assertEqual(resilient.call_args.kwargs["timeout"], net.LIGHT_PROBE_TIMEOUT)


if __name__ == "__main__":
    unittest.main(verbosity=2)