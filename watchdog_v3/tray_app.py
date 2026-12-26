# -*- coding: utf-8 -*-
"""Windows system-tray launcher for the manual-click fallback test edition."""
import ctypes
import json
import os
import sys
import threading
import time
import webbrowser

import pystray

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    RESOURCE_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    RESOURCE_DIR = APP_DIR
if not getattr(sys, "frozen", False):
    # Only use source-folder imports outside the EXE. A frozen EXE must import
    # its bundled modules, never stray .py files sitting next to the EXE.
    if APP_DIR not in sys.path:
        sys.path.insert(0, APP_DIR)
    if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config_store  # noqa: E402
import modern_ui  # noqa: E402
import startup_manager  # noqa: E402
import tray_visuals  # noqa: E402
import watchdog  # noqa: E402
from portal_ui import CDP_PORT  # noqa: E402

APP_NAME = "重庆交通大学网络看门狗"
APP_EDITION = "手动点击测试版"
APP_TITLE = "%s · %s" % (APP_NAME, APP_EDITION)
STARTUP_ID = "Click"
ACTIVATION_EVENT = "CampusNetClick_ShowPanel_CQJTU_v1"


def close_our_edge():
    """Close only the dedicated watchdog Edge instance on CDP_PORT."""
    try:
        import urllib.request
        import websocket

        with urllib.request.urlopen(
            "http://127.0.0.1:%d/json/version" % CDP_PORT, timeout=2.0
        ) as resp:
            info = json.loads(resp.read().decode("utf-8", "ignore"))
        ws_url = info.get("webSocketDebuggerUrl")
        if ws_url:
            ws = websocket.create_connection(ws_url, timeout=3.0)
            try:
                ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
                time.sleep(0.3)
            finally:
                try:
                    ws.close()
                except Exception:
                    pass
    except Exception:
        pass


def show_already_running():
    try:
        ctypes.windll.user32.MessageBoxW(
            0,
            "%s已在运行。\n请查看右下角托盘图标。" % APP_TITLE,
            APP_TITLE,
            0x40,
        )
    except Exception:
        pass


def notify(icon_obj, title, message):
    try:
        if icon_obj is not None:
            icon_obj.notify(message, title)
            return True
    except Exception as exc:
        watchdog.warn("tray notify failed: %r" % (exc,))
    return False


def main():
    autostart = len(sys.argv) == 2 and sys.argv[1] == "--autostart"
    # Keep CLI compatibility when someone passes --once / --install / --help.
    if len(sys.argv) > 1 and not autostart:
        watchdog.main()
        return 0

    mutex = watchdog.acquire_single_instance()
    if mutex is None:
        watchdog.info("another watchdog instance is already running; activating main window")
        if not autostart:
            try:
                ctypes.windll.user32.AllowSetForegroundWindow(-1)
            except Exception:
                pass
            if not modern_ui.signal_activation_event(ACTIVATION_EVENT):
                watchdog.warn("activation event unavailable; showing fallback message")
                show_already_running()
        return 0

    stop_event = threading.Event()
    try:
        startup_manager.refresh_if_enabled(STARTUP_ID)
    except Exception as exc:
        watchdog.warn("autostart refresh failed: %r" % (exc,))
    activation_event = modern_ui.create_activation_event(ACTIVATION_EVENT)
    worker = threading.Thread(
        target=watchdog.run_daemon,
        args=(stop_event, mutex),
        name="watchdog-daemon",
        daemon=True,
    )
    worker.start()

    def open_panel(tab):
        threading.Thread(
            target=modern_ui.open_panel,
            kwargs={
                "tab": tab,
                "status_provider": watchdog.get_status,
                "log_func": watchdog.info,
            },
            name="panel-launcher",
            daemon=True,
        ).start()

    def on_activate_request():
        watchdog.info("open-main-window request received")
        open_panel("settings")

    if activation_event:
        threading.Thread(
            target=modern_ui.listen_activation_event,
            args=(activation_event, stop_event, on_activate_request, watchdog.info),
            name="panel-activation-listener",
            daemon=True,
        ).start()

    def on_open_panel(icon, item):
        watchdog.info("tray menu: open main window clicked")
        open_panel("settings")

    def on_reconnect(icon, item):
        watchdog.info("tray menu: reconnect clicked")
        threading.Thread(
            target=watchdog.manual_recovery,
            name="manual-recovery",
            daemon=True,
        ).start()

    def make_isp_handler(code):
        def _handler(icon, item):
            try:
                cfg = config_store.save_isp(code)
                watchdog.info("tray menu: isp changed to %s" % cfg.get("isp"))
                notify(
                    icon,
                    APP_NAME,
                    "运营商已切换为：%s\n下次重连将立即生效。" % config_store.isp_label(code),
                )
            except Exception as exc:
                watchdog.warn("tray menu: change isp failed: %r" % (exc,))
                open_panel("settings")
        return _handler

    def make_isp_checked(code):
        return lambda item: config_store.load_settings().get("isp") == code

    def make_network_mode_handler(code):
        def _handler(icon, item):
            try:
                cfg = config_store.save_preferences(network_mode=code)
                watchdog.info("tray menu: network_mode changed to %s" % cfg.get("network_mode"))
                notify(
                    icon,
                    APP_NAME,
                    "网络模式已切换为：%s\n下次重连将立即生效。"
                    % config_store.NETWORK_MODE_LABEL.get(code, code),
                )
            except Exception as exc:
                watchdog.warn("tray menu: change network_mode failed: %r" % (exc,))
                open_panel("settings")
        return _handler

    def make_network_mode_checked(code):
        return lambda item: config_store.load_settings().get("network_mode") == code

    def on_toggle_startup(icon, item):
        try:
            enabled = startup_manager.toggle(STARTUP_ID)
            watchdog.info("tray menu: autostart toggled -> %s" % enabled)
            notify(
                icon,
                APP_NAME,
                "已开启开机启动。" if enabled else "已关闭开机启动。",
            )
        except Exception as exc:
            watchdog.warn("tray menu: autostart toggle failed: %r" % (exc,))

    def on_toggle_log_disconnects(icon, item):
        try:
            current = config_store.load_settings().get("log_disconnects", True)
            cfg = config_store.save_preferences(log_disconnects=not current)
            enabled = bool(cfg.get("log_disconnects"))
            watchdog.info("tray menu: log_disconnects toggled -> %s" % enabled)
            notify(
                icon,
                APP_NAME,
                "已开启运营商断线日志。" if enabled else "已关闭运营商断线日志。",
            )
        except Exception as exc:
            watchdog.warn("tray menu: log_disconnects toggle failed: %r" % (exc,))

    def on_open_project(icon, item):
        watchdog.info("tray menu: open project page clicked")
        try:
            webbrowser.open(config_store.PROJECT_URL)
        except Exception as exc:
            watchdog.warn("open project page failed: %r" % (exc,))
            notify(icon, APP_NAME, "无法打开项目主页：\n%s" % config_store.PROJECT_URL)

    def on_exit(icon, item):
        watchdog.info("tray menu: exit clicked")
        stop_event.set()
        try:
            modern_ui.close_all_windows()
        except Exception as exc:
            watchdog.warn("close panels failed: %r" % (exc,))
        close_our_edge()
        try:
            icon.visible = False
        except Exception:
            pass
        try:
            icon.stop()
        except Exception:
            pass
        # Guarantee no hidden UI/Edge helper keeps the process alive after Exit.
        threading.Timer(1.2, lambda: os._exit(0)).start()

    isp_menu = pystray.Menu(
        *[
            pystray.MenuItem(
                label,
                make_isp_handler(code),
                checked=make_isp_checked(code),
            )
            for code, label, _suffix in config_store.ISP_CHOICES
        ]
    )
    network_mode_menu = pystray.Menu(
        *[
            pystray.MenuItem(
                label,
                make_network_mode_handler(code),
                checked=make_network_mode_checked(code),
            )
            for code, label in config_store.NETWORK_MODE_CHOICES
        ]
    )

    menu = pystray.Menu(
        pystray.MenuItem("打开主窗口", on_open_panel, default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(
            lambda item: "状态：%s" % tray_visuals.state_label_zh(
                tray_visuals.categorize_status(watchdog.get_status())
            ),
            None,
            enabled=False,
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("运营商", isp_menu),
        pystray.MenuItem("网络模式", network_mode_menu),
        pystray.MenuItem(
            "开机启动",
            on_toggle_startup,
            checked=lambda item: startup_manager.is_enabled(STARTUP_ID),
        ),
        pystray.MenuItem(
            "记录运营商断线日志",
            on_toggle_log_disconnects,
            checked=lambda item: bool(
                config_store.load_settings().get("log_disconnects", True)
            ),
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("立即重连", on_reconnect),
        pystray.MenuItem("项目地址（GitHub）", on_open_project),
        pystray.MenuItem("退出", on_exit),
    )
    base_icon = tray_visuals.load_icon(RESOURCE_DIR, (20, 92, 190, 255))
    icon = pystray.Icon(
        "CQJTU-Watchdog-Click",
        tray_visuals.with_status_dot(base_icon, "starting"),
        "%s - %s" % (APP_TITLE, tray_visuals.state_label_zh("starting")),
        menu,
    )

    def status_monitor(icon_obj):
        last_state = None
        outage_announced = False
        while not stop_event.is_set():
            state = tray_visuals.categorize_status(watchdog.get_status())
            if state != last_state:
                try:
                    icon_obj.icon = tray_visuals.with_status_dot(base_icon, state)
                    icon_obj.title = "%s - %s" % (
                        APP_TITLE,
                        tray_visuals.state_label_zh(state),
                    )
                except Exception as exc:
                    watchdog.warn("tray status update failed: %r" % (exc,))

                if state in ("offline", "recovering"):
                    if not outage_announced:
                        outage_announced = True
                        watchdog.info("tray notify: network disconnected")
                        notify(
                            icon_obj,
                            "网络已断开",
                            "检测到校园网断开，正在自动重连…",
                        )
                elif state == "online":
                    if outage_announced:
                        outage_announced = False
                        watchdog.info("tray notify: network recovered")
                        notify(
                            icon_obj,
                            "网络已恢复",
                            "校园网已重新连接，现在可以正常上网。",
                        )
                elif state == "unconfigured" and last_state != "unconfigured":
                    outage_announced = False
                    notify(
                        icon_obj,
                        "尚未配置账号",
                        "请打开主窗口，填写自己的校园网账号。",
                    )
                last_state = state
            if stop_event.wait(1.0):
                break

    def setup(icon_obj):
        icon_obj.visible = True
        try:
            hwnd = ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None)
            watchdog.info("tray icon visible (shell_tray_found=%s)" % bool(hwnd))
        except Exception as exc:
            watchdog.info("tray icon visible (shell check error: %r)" % (exc,))
        threading.Thread(
            target=status_monitor, args=(icon_obj,), name="tray-status", daemon=True
        ).start()
        if not autostart:
            watchdog.info("desktop launch: opening main window")
            open_panel("settings")

    watchdog.info("tray icon starting: %s" % APP_TITLE)
    try:
        icon.run(setup=setup)
    except Exception as exc:
        watchdog.error("tray icon failed: %r" % (exc,))
        # Keep the watchdog alive even if the tray shell is unavailable.
        try:
            while worker.is_alive() and not stop_event.is_set():
                worker.join(1.0)
        except KeyboardInterrupt:
            stop_event.set()
    finally:
        stop_event.set()
        try:
            modern_ui.close_all_windows()
        except Exception:
            pass
        try:
            modern_ui.close_activation_event(activation_event)
        except Exception:
            pass
        close_our_edge()
        watchdog.info("tray app exited")
    return 0


if __name__ == "__main__":
    sys.exit(main())