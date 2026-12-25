# -*- coding: utf-8 -*-
"""Per-user Windows autostart (HKCU Run) helper for the tray EXEs."""
import os
import sys

try:
    import winreg
except Exception:  # pragma: no cover - non-Windows
    winreg = None

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _value_name(app_id):
    return "CQJTU-NetWatchdog-" + str(app_id)


def _startup_command():
    if getattr(sys, "frozen", False):
        return '"%s" --autostart' % os.path.abspath(sys.executable)
    script = os.path.abspath(sys.argv[0])
    exe = os.path.abspath(sys.executable)
    exe_dir = os.path.dirname(exe)
    pythonw = os.path.join(exe_dir, "pythonw.exe")
    if os.path.exists(pythonw):
        exe = pythonw
    return '"%s" "%s" --autostart' % (exe, script)


def is_enabled(app_id):
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, _value_name(app_id))
            return bool(str(value or "").strip())
    except Exception:
        return False


def enable(app_id):
    if winreg is None:
        return False
    command = _startup_command()
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
    ) as key:
        winreg.SetValueEx(key, _value_name(app_id), 0, winreg.REG_SZ, command)
    return True


def disable(app_id):
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, _value_name(app_id))
    except FileNotFoundError:
        pass
    except OSError:
        pass
    return True


def toggle(app_id):
    if is_enabled(app_id):
        disable(app_id)
        return False
    enable(app_id)
    return True


def refresh_if_enabled(app_id):
    """Update older Run entries so boot starts silently in tray (--autostart)."""
    if winreg is None or not is_enabled(app_id):
        return False
    try:
        enable(app_id)
        return True
    except Exception:
        return False