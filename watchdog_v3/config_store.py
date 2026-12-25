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
DEFAULT_NETWORK_MODE = "auto"
DEFAULT_SSID = "cqjtu-wlan"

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

# (code, Chinese label)
NETWORK_MODE_CHOICES = (
    ("auto", "自动（有线优先）"),
    ("wired", "仅限有线"),
    ("wifi", "仅限无线"),
)
NETWORK_MODE_LABEL = {code: label for code, label in NETWORK_MODE_CHOICES}
_NETWORK_MODE_ALIASES = {
    "auto": "auto",
    "automatic": "auto",
    "自动": "auto",
    "wired": "wired",
    "ethernet": "wired",
    "lan": "wired",
    "有线": "wired",
    "wifi": "wifi",
    "wi-fi": "wifi",
    "wireless": "wifi",
    "wlan": "wifi",
    "无线": "wifi",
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


def normalize_network_mode(mode):
    code = str(mode if mode is not None else "").strip().lower()
    if not code:
        return DEFAULT_NETWORK_MODE
    return _NETWORK_MODE_ALIASES.get(code, DEFAULT_NETWORK_MODE)


def normalize_ssid(ssid):
    value = str(ssid if ssid is not None else "").strip()
    return value or DEFAULT_SSID


def _normalize_ac(values):
    return str(values if values is not None else "").strip()


def is_configured(settings=None):
    cfg = settings if settings is not None else load_settings()
    return bool(str(cfg.get("account") or "").strip() and str(cfg.get("password") or ""))


def _read_raw():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, dict):
                return loaded
    except Exception:
        pass
    return {}


def load_settings():
    data = _read_raw()
    account = str(data.get("account") or "").strip()
    password = str(data.get("password") or "")
    isp = normalize_isp(data.get("isp"))
    network_mode = normalize_network_mode(data.get("network_mode"))
    ssid = normalize_ssid(data.get("ssid"))
    ac_ip = _normalize_ac(data.get("ac_ip"))
    ac_name = _normalize_ac(data.get("ac_name"))
    return {
        "account": account,
        "password": password,
        "isp": isp,
        "network_mode": network_mode,
        "ssid": ssid,
        "ac_ip": ac_ip,
        "ac_name": ac_name,
    }


def _write_data(data):
    folder = os.path.dirname(CONFIG_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with _LOCK:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)


def save_settings(account, password, isp=None, network_mode=None, ssid=None,
                  ac_ip=None, ac_name=None):
    account = str(account or "").strip()
    password = str(password or "")
    if not account:
        raise ValueError("请填写账号")
    if not password:
        raise ValueError("请填写密码")
    current = load_settings()
    if isp is None:
        isp = current.get("isp", DEFAULT_ISP)
    if network_mode is None:
        network_mode = current.get("network_mode", DEFAULT_NETWORK_MODE)
    if ssid is None:
        ssid = current.get("ssid", DEFAULT_SSID)
    if ac_ip is None:
        ac_ip = current.get("ac_ip", "")
    if ac_name is None:
        ac_name = current.get("ac_name", "")
    data = {
        "account": account,
        "password": password,
        "isp": normalize_isp(isp),
        "network_mode": normalize_network_mode(network_mode),
        "ssid": normalize_ssid(ssid),
        "ac_ip": _normalize_ac(ac_ip),
        "ac_name": _normalize_ac(ac_name),
    }
    _write_data(data)
    return data


def save_preferences(isp=None, network_mode=None, ssid=None, ac_ip=None, ac_name=None):
    """Update preferences while preserving saved credentials (or empty ones)."""
    current = load_settings()
    data = {
        "account": current.get("account", ""),
        "password": current.get("password", ""),
        "isp": normalize_isp(current.get("isp", DEFAULT_ISP))
        if isp is None else normalize_isp(isp),
        "network_mode": current.get("network_mode", DEFAULT_NETWORK_MODE)
        if network_mode is None else normalize_network_mode(network_mode),
        "ssid": current.get("ssid", DEFAULT_SSID) if ssid is None else normalize_ssid(ssid),
        "ac_ip": current.get("ac_ip", "") if ac_ip is None else _normalize_ac(ac_ip),
        "ac_name": current.get("ac_name", "") if ac_name is None else _normalize_ac(ac_name),
    }
    _write_data(data)
    return data


def save_isp(isp):
    """Change operator selection only, preserving saved credentials."""
    current = load_settings()
    if not is_configured(current):
        raise ValueError("请先设置账号密码")
    return save_settings(current["account"], current["password"], isp)


def config_path():
    return CONFIG_PATH