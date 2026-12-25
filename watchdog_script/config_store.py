# -*- coding: utf-8 -*-
"""Local shared account settings for the CQJTU campus network watchdog.

Published builds contain NO account or password.  The user enters credentials
in the local settings panel/tray; they are stored only in
``campus_settings.json`` next to the EXE (or CAMPUS_SETTINGS_PATH).
"""
import json
import os
import sys
import threading

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

CONFIG_PATH = os.environ.get(
    "CAMPUS_SETTINGS_PATH", os.path.join(BASE_DIR, "campus_settings.json")
)
DEFAULT_ACCOUNT = ""
DEFAULT_PASSWORD = ""
DEFAULT_ISP = "telecom"

# (code, Chinese label, portal suffix)
ISP_CHOICES = (
    ("telecom", "电信", "@telecom"),
    ("cmcc", "移动", "@cmcc"),
    ("unicom", "联通", "@unicom"),
    ("campus", "校园网（无后缀）", ""),
)
ISP_SUFFIX = {code: suffix for code, _label, suffix in ISP_CHOICES}
ISP_LABEL = {code: label for code, label, _suffix in ISP_CHOICES}
_ISP_ALIASES = {
    "telecom": "telecom",
    "电信": "telecom",
    "ct": "telecom",
    "cmcc": "cmcc",
    "移动": "cmcc",
    "unicom": "unicom",
    "联通": "unicom",
    "campus": "campus",
    "none": "campus",
    "default": "campus",
    "校园网": "campus",
    "无后缀": "campus",
}
_LOCK = threading.Lock()


def normalize_isp(isp):
    code = str(isp if isp is not None else "").strip().lower().lstrip("@")
    if not code:
        return DEFAULT_ISP
    return _ISP_ALIASES.get(code, DEFAULT_ISP)


def isp_suffix(isp):
    """Portal request suffix: @telecom / @cmcc / @unicom / ''."""
    return ISP_SUFFIX[normalize_isp(isp)]


def isp_portal_value(isp):
    """Value of the portal's <input name="network"> radio button."""
    return isp_suffix(isp)


def isp_label(isp):
    return ISP_LABEL[normalize_isp(isp)]


def is_configured(settings=None):
    cfg = settings if settings is not None else load_settings()
    return bool(str(cfg.get("account") or "").strip() and str(cfg.get("password") or ""))


def load_settings():
    data = {}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, dict):
                data = loaded
    except Exception:
        data = {}
    account = str(data.get("account") or "").strip()
    password = str(data.get("password") or "")
    isp = normalize_isp(data.get("isp"))
    return {"account": account, "password": password, "isp": isp}


def save_settings(account, password, isp=None):
    account = str(account or "").strip()
    password = str(password or "")
    if not account:
        raise ValueError("请填写账号")
    if not password:
        raise ValueError("请填写密码")
    current = load_settings()
    if isp is None:
        isp = current.get("isp", DEFAULT_ISP)
    isp = normalize_isp(isp)
    data = {"account": account, "password": password, "isp": isp}
    folder = os.path.dirname(CONFIG_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with _LOCK:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)
    return data


def save_isp(isp):
    """Change operator selection only, preserving saved credentials."""
    current = load_settings()
    if not is_configured(current):
        raise ValueError("请先设置账号密码")
    return save_settings(current["account"], current["password"], isp)


def config_path():
    return CONFIG_PATH