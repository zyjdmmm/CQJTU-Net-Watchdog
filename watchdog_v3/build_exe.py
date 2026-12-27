# -*- coding: utf-8 -*-
"""Build the manual-click fallback EXE (Windows-only test edition)."""
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
ICON = os.path.join(BASE, "assets", "app_icon.ico")
ICON_PNG = os.path.join(BASE, "assets", "app_icon.png")
ENTRY = os.path.join(BASE, "tray_app.py")
APP_EXE_NAME = "重庆交通大学网络看门狗-手动点击测试版"

if not os.path.exists(ICON):
    subprocess.check_call([sys.executable, os.path.join(BASE, "make_icon.py")])

cmd = [
    sys.executable,
    "-m",
    "PyInstaller",
    "--noconfirm",
    "--clean",
    "--onefile",
    "--windowed",
    "--name",
    APP_EXE_NAME,
    "--icon",
    ICON,
    "--add-data",
    "%s;assets" % ICON,
    "--add-data",
    "%s;assets" % ICON_PNG,
    "--collect-submodules",
    "pystray",
    "--hidden-import",
    "portal_login_ui",
    "--hidden-import",
    "portal_logout_ui",
    "--hidden-import",
    "portal_ui",
    "--hidden-import",
    "watchdog",
    "--hidden-import",
    "config_store",
    "--hidden-import",
    "network_utils",
    "--hidden-import",
    "modern_ui",
    "--hidden-import",
    "startup_manager",
    "--hidden-import",
    "tray_visuals",
    ENTRY,
]
print("running pyinstaller build (manual click test edition)")
subprocess.check_call(cmd, cwd=BASE)
print("built:", os.path.join(BASE, "dist", APP_EXE_NAME + ".exe"))