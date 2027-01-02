# -*- coding: utf-8 -*-
"""Offline static checks for the macOS menu-bar and HarmonyOS ArkTS ports."""
import json
import os
import plistlib
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as f:
        return f.read()


def _json5(rel):
    text = _read(rel)
    return json.loads(text)


class MacOSSourceTests(unittest.TestCase):
    def test_swift_sources_exist_and_match_protocol(self):
        portal = _read("macos_app/Sources/CQJTUWatchdog/PortalClient.swift")
        model = _read("macos_app/Sources/CQJTUWatchdog/WatchdogModel.swift")
        content = _read("macos_app/Sources/CQJTUWatchdog/ContentView.swift")
        app = _read("macos_app/Sources/CQJTUWatchdog/CQJTUWatchdogApp.swift")
        log = _read("macos_app/Sources/CQJTUWatchdog/DisconnectLog.swift")

        for token in [
            'portalHost = "172.19.7.17"',
            'probe204URL = URL(string: "http://connect.rom.miui.com/generate_204")',
            'logoutEndpoint = "http://172.19.7.17:801/eportal/portal/logout"',
            'connectionProxyDictionary = [:]',
            'legacyWifiAcIp = "172.30.20.254"',
            'legacyWifiAcName = "Ruijie_Ac_e7b008"',
            'if wireless { add(legacyWifiAcIp, legacyWifiAcName, "legacy_wifi") }',
            'queryChkstatus()',
            'fakeOnline = chk.parsed && chk.online',
            'only for fake-online / conflict',
        ]:
            self.assertIn(token, portal)
        self.assertIn("connectionProxyDictionary = [:]", portal)
        self.assertIn("SCNetworkInterfaceCopyAll", portal)
        self.assertIn("SCDynamicStoreCopyValue", portal)
        self.assertIn('virtualPrefixes = ["utun", "ipsec", "ppp"', portal)

        self.assertIn('@Published var account: String', model)
        self.assertIn('@Published var isp: ISP', model)
        self.assertIn("KeychainStore.savePassword(password)", model)
        self.assertIn("KeychainStore.loadPassword()", model)
        self.assertIn("private func recordOutage", model)
        self.assertIn("Date().timeIntervalSince(t) < 180", model)

        self.assertIn('Text("账号设置")', content)
        self.assertIn('"教工号或学号"', content)
        self.assertIn('"初始密码为身份证后6位"', content)
        self.assertIn('Text("断线日志")', content)
        self.assertIn("github.com/zyjdmmm/CQJTU-Net-Watchdog", content)
        for label in ["电信", "移动", "联通", "校园网"]:
            self.assertIn(label, portal)

        self.assertIn("NSStatusBar.system.statusItem", app)
        self.assertIn("SMAppService.mainApp", app)
        self.assertIn("打开主窗口", app)
        self.assertIn("开机启动", app)
        self.assertIn("LSUIElement", _read("macos_app/Resources/Info.plist"))
        self.assertIn("disconnect_events.log", log)
        self.assertIn("CQJTU_WATCHDOG_DATA_DIR", log)
        self.assertIn("~/Library/Application Support/CQJTU-Net-Watchdog", content)

    def test_info_plist_and_package(self):
        with open(os.path.join(ROOT, "macos_app/Resources/Info.plist"), "rb") as f:
            info = plistlib.load(f)
        self.assertTrue(info["LSUIElement"])
        self.assertEqual(info["LSMinimumSystemVersion"], "13.0")
        self.assertEqual(info["CFBundleShortVersionString"], "2.10")
        self.assertEqual(info["CFBundleExecutable"], "CQJTUWatchdog")
        pkg = _read("macos_app/Package.swift")
        self.assertIn(".macOS(.v13)", pkg)
        self.assertIn(".executableTarget(", pkg)
        self.assertIn(".testTarget(", pkg)
        tests = _read("macos_app/Tests/CQJTUWatchdogTests/PortalClientTests.swift")
        self.assertIn("@testable import CQJTUWatchdog", tests)
        self.assertIn("testAcCandidatesOrderAndWiredExcludesLegacyWifi", tests)
        self.assertIn("testLocalNetworkInfoIsSafeToProbe", tests)

    def test_build_scripts_and_workflow(self):
        script = _read("macos_app/build_macos.sh")
        self.assertIn("swift build -c release --arch arm64 --arch x86_64", script)
        self.assertIn("codesign --force --deep --sign -", script)
        self.assertIn("CQJTU-Net-Watchdog-v${VERSION}-macOS.zip", script)
        workflow = _read(".github/workflows/build-macos.yml")
        self.assertIn("runs-on: macos-15", workflow)
        self.assertIn("swift test", workflow)
        self.assertIn("bash macos_app/build_macos.sh", workflow)
        self.assertIn("actions/upload-artifact@v4", workflow)


class HarmonyOSSourceTests(unittest.TestCase):
    def test_ets_core_protocol_and_flow(self):
        portal = _read("harmony_app/entry/src/main/ets/service/PortalClient.ets")
        engine = _read("harmony_app/entry/src/main/ets/service/WatchdogEngine.ets")
        page = _read("harmony_app/entry/src/main/ets/pages/Index.ets")
        entry = _read("harmony_app/entry/src/main/ets/entryability/EntryAbility.ets")

        for token in [
            "PORTAL_HOST: string = '172.19.7.17'",
            "PROBE_204_URL: string = 'http://connect.rom.miui.com/generate_204'",
            "LOGOUT_ENDPOINT: string = 'http://172.19.7.17:801/eportal/portal/logout'",
            "autoRedirect: false",
            "proxy: 'no-proxy'",
            "LEGACY_WIFI_AC_IP: string = '172.30.20.254'",
            "add(context.acIp, context.acName, 'portal')",
            "add('', '', 'empty')",
            "if (wireless) {",
            "queryChkstatus()",
            "const fakeOnline = chk.parsed && chk.online;",
            "resp.conflict && !loggedOut",
            "caps.bearerTypes[j] === 1",
            "caps.bearerTypes[j] === 3",
            "isUsableIP(addr)",
        ]:
            self.assertIn(token, portal)
        self.assertNotIn("wlan_ac_ip: '172.30.20.254'", portal)
        self.assertNotIn("wlan_ac_name: 'Ruijie_Ac_e7b008'", portal)

        for token in [
            "requestEnableNotification",
            "startBackgroundRunning(ctx, backgroundTaskManager.BackgroundMode.DATA_TRANSFER, agent)",
            "notificationManager.publish(request)",
            "disconnect_events.log",
            "if (this.wasOnline) {",
            "recordOutage(info.ip)",
            "Date.now() - this.lastManualAt < 180000",
            "preferences.getPreferencesSync(context, { name: 'cqjtu_watchdog' })",
            "autoStartIfNeeded",
        ]:
            self.assertIn(token, engine)

        for token in [
            "教工号或学号",
            "初始密码为身份证后6位",
            "电信", "移动", "联通", "校园网",
            "断线日志",
            "使用帮助",
            "github.com/zyjdmmm/CQJTU-Net-Watchdog",
            "openLink",
        ]:
            self.assertIn(token, portal + page)
        self.assertIn("WatchdogEngine.getInstance().attachContext", entry)
        self.assertIn("requestNotificationPermission()", entry)
        self.assertIn("autoStartIfNeeded()", entry)

    def test_module_configs_and_resources(self):
        app = _json5("harmony_app/AppScope/app.json5")
        self.assertEqual(app["app"]["bundleName"], "com.cqjtu.watchdog")
        self.assertEqual(app["app"]["versionName"], "2.10")
        module = _json5("harmony_app/entry/src/main/module.json5")["module"]
        self.assertEqual(module["mainElement"], "EntryAbility")
        self.assertIn("phone", module["deviceTypes"])
        self.assertIn("tablet", module["deviceTypes"])
        self.assertEqual(module["abilities"][0]["backgroundModes"], ["dataTransfer"])
        perms = {p["name"] for p in module["requestPermissions"]}
        self.assertIn("ohos.permission.INTERNET", perms)
        self.assertIn("ohos.permission.GET_NETWORK_INFO", perms)
        self.assertIn("ohos.permission.KEEP_BACKGROUND_RUNNING", perms)
        profile = _json5("harmony_app/build-profile.json5")["app"]["products"][0]
        self.assertEqual(profile["compatibleSdkVersion"], "5.0.0(12)")
        pages = _json5("harmony_app/entry/src/main/resources/base/profile/main_pages.json")
        self.assertEqual(pages["src"], ["pages/Index"])
        for rel in [
            "harmony_app/AppScope/resources/base/media/app_icon.png",
            "harmony_app/entry/src/main/resources/base/media/startIcon.png",
            "harmony_app/hvigorfile.ts",
            "harmony_app/entry/hvigorfile.ts",
            "harmony_app/entry/src/main/ets/entryability/EntryAbility.ets",
            "harmony_app/README.md",
        ]:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, rel)), rel)

    def test_all_json5_configs_parse(self):
        for base, dirs, files in os.walk(os.path.join(ROOT, "harmony_app")):
            dirs[:] = [d for d in dirs if d not in ("build", ".hvigor", "oh_modules")]
            for name in files:
                if name.endswith((".json", ".json5")):
                    rel = os.path.relpath(os.path.join(base, name), ROOT)
                    json.loads(_read(rel))

    def test_source_delimiters_balanced(self):
        targets = []
        for root_rel in ["harmony_app"]:
            for base, dirs, files in os.walk(os.path.join(ROOT, root_rel)):
                dirs[:] = [d for d in dirs if d not in (".build", "build", "oh_modules")]
                for name in files:
                    if name.endswith((".ets", ".ts")):
                        targets.append(os.path.join(base, name))
        self.assertGreater(len(targets), 4)
        for path in targets:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
            stack = []
            pairs = {")": "(", "]": "[", "}": "{"}
            i = 0
            state = "code"
            quote = ""
            regex_class = False
            while i < len(text):
                ch = text[i]
                nxt = text[i + 1] if i + 1 < len(text) else ""
                if state == "code":
                    if ch == "/" and nxt == "/":
                        state = "line_comment"
                        i += 2
                        continue
                    if ch == "/" and nxt == "*":
                        state = "block_comment"
                        i += 2
                        continue
                    if ch == "/":
                        prev = text[:i].rstrip()
                        if not prev or prev[-1] in "=(,:;[!&|?{}" or prev.split()[-1] == "return":
                            state = "regex"
                            regex_class = False
                            i += 1
                            continue
                    if ch in ("'", '"'):
                        state = "string"
                        quote = ch
                        i += 1
                        continue
                    if ch == "`":
                        state = "template"
                        i += 1
                        continue
                    if ch in "([{":
                        stack.append(ch)
                    elif ch in ")]}":
                        if not stack or stack[-1] != pairs[ch]:
                            self.fail("unbalanced delimiter in %s at offset %d" % (path, i))
                        stack.pop()
                elif state == "line_comment":
                    if ch == "\n":
                        state = "code"
                elif state == "block_comment":
                    if ch == "*" and nxt == "/":
                        state = "code"
                        i += 2
                        continue
                elif state == "regex":
                    if ch == "\\":
                        i += 2
                        continue
                    if ch == "[":
                        regex_class = True
                    elif ch == "]":
                        regex_class = False
                    elif ch == "/" and not regex_class:
                        state = "code"
                elif state == "string":
                    if ch == "\\":
                        i += 2
                        continue
                    if ch == quote:
                        state = "code"
                elif state == "template":
                    if ch == "\\":
                        i += 2
                        continue
                    if ch == "`":
                        state = "code"
                i += 1
            self.assertEqual(stack, [], "unclosed delimiter in %s" % path)


class SharedParityTests(unittest.TestCase):
    def test_protocol_constants_align_across_new_platforms(self):
        mac = _read("macos_app/Sources/CQJTUWatchdog/PortalClient.swift")
        harmony = _read("harmony_app/entry/src/main/ets/service/PortalClient.ets")
        for token in ["172.19.7.17", "http://connect.rom.miui.com/generate_204",
                      "Ruijie_Ac_e7b008", "172.30.20.254", "@telecom", "@cmcc", "@unicom"]:
            self.assertIn(token, mac)
            self.assertIn(token, harmony)

    def test_no_personal_credentials_or_runtime_logs_committed(self):
        for rel in ["macos_app", "harmony_app"]:
            for base, dirs, files in os.walk(os.path.join(ROOT, rel)):
                dirs[:] = [d for d in dirs if d not in (".build", "build", "node_modules", "dist", ".hvigor", "oh_modules")]
                for name in files:
                    lower = name.lower()
                    self.assertFalse(lower.endswith((".exe", ".log", ".zip", ".hap")), name)
                    path = os.path.join(base, name)
                    if lower.endswith((".swift", ".ets", ".ts", ".json", ".json5", ".md", ".sh", ".plist")):
                        text = _read(os.path.relpath(path, ROOT))
                        self.assertNotIn("campus_settings.json", text)
                        self.assertNotIn("真实密码", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)