# -*- coding: utf-8 -*-
"""Local account, logging and runtime paths for the CQJTU campus network watchdog.

Published builds contain NO account or password.  The user enters credentials
in the local settings panel/tray; they are stored only under the per-user
application data directory (on Windows: %LOCALAPPDATA%\\CQJTU-Net-Watchdog),
never next to the EXE.  Environment overrides: CAMPUS_SETTINGS_PATH,
CAMPUS_DATA_DIR, CAMPUS_SCRIPT_LOG, CAMPUS_CLICK_LOG, CAMPUS_SCRIPT_GATE,
CAMPUS_DISCONNECT_LOG.
"""
import datetime
import json
import os
import re
import shutil
import sys
import threading
import time

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

APP_DATA_DIR_NAME = "CQJTU-Net-Watchdog"
PROJECT_URL = "https://github.com/zyjdmmm/CQJTU-Net-Watchdog"
DEFAULT_ACCOUNT = ""
DEFAULT_PASSWORD = ""
DEFAULT_ISP = "telecom"
DEFAULT_NETWORK_MODE = "auto"
DEFAULT_SSID = "cqjtu-wlan"
DEFAULT_LOG_DISCONNECTS = True


def default_data_dir():
    """Per-user writable directory for settings, logs, gate and Edge profiles."""
    override = os.environ.get("CAMPUS_DATA_DIR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return os.path.join(base, APP_DATA_DIR_NAME)
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return os.path.join(base, "cqjtu-net-watchdog")


DATA_DIR = default_data_dir()
LEGACY_SETTINGS_PATH = os.path.join(BASE_DIR, "campus_settings.json")
CONFIG_PATH = os.environ.get(
    "CAMPUS_SETTINGS_PATH", os.path.join(DATA_DIR, "campus_settings.json")
)
SCRIPT_LOG_PATH = os.environ.get(
    "CAMPUS_SCRIPT_LOG", os.path.join(DATA_DIR, "script_watchdog.log")
)
CLICK_LOG_PATH = os.environ.get(
    "CAMPUS_CLICK_LOG", os.path.join(DATA_DIR, "watchdog.log")
)
GATE_PATH = os.environ.get(
    "CAMPUS_SCRIPT_GATE", os.path.join(DATA_DIR, "script_recovery.gate")
)
DISCONNECT_LOG_PATH = os.environ.get(
    "CAMPUS_DISCONNECT_LOG", os.path.join(DATA_DIR, "disconnect_events.log")
)
UI_PROFILE_DIR = os.path.join(DATA_DIR, "edge_ui_profile")
PORTAL_PROFILE_DIR = os.path.join(DATA_DIR, "edge_profile_v2")
EVIDENCE_DIR = os.path.join(DATA_DIR, "browser_evidence")
MANUAL_ACTION_MARKER = os.path.join(DATA_DIR, "manual_disconnect.marker")
MIGRATION_MARKER = os.path.join(DATA_DIR, "layout_v2.migrated")
DISCONNECT_LOG_HEADER = (
    "# 运营商主动断线日志（仅记录看门狗运行期间、网络链路正常但被运营商断开的时刻）\n"
)

# Old v2.2/v2.3 runtime files that used to sit next to the EXE.
_LEGACY_RUNTIME_NAMES = (
    "campus_settings.json",
    "script_watchdog.log",
    "watchdog.log",
    "script_recovery.gate",
    "edge_ui_profile",
    "edge_profile_v2",
    "browser_evidence",
)

# (code, Chinese label, portal suffix)
ISP_CHOICES = (
    ("telecom", "电信", "@telecom"),
    ("cmcc", "移动", "@cmcc"),
    ("unicom", "联通", "@unicom"),
    ("campus", "校园网", ""),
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
    "cu": "unicom",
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
_DISCONNECT_LOCK = threading.Lock()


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
    """Always auto-detect the current network (wired first, then Wi-Fi)."""
    return DEFAULT_NETWORK_MODE


def normalize_ssid(ssid):
    value = str(ssid if ssid is not None else "").strip()
    return value or DEFAULT_SSID


def normalize_log_disconnects(value):
    """Operator disconnect logging is always on; no user toggle needed."""
    return True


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
    log_disconnects = normalize_log_disconnects(data.get("log_disconnects"))
    return {
        "account": account,
        "password": password,
        "isp": isp,
        "network_mode": network_mode,
        "ssid": ssid,
        "log_disconnects": log_disconnects,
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


def save_settings(
    account, password, isp=None, network_mode=None, ssid=None, log_disconnects=None
):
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
    if log_disconnects is None:
        log_disconnects = current.get("log_disconnects", DEFAULT_LOG_DISCONNECTS)
    data = {
        "account": account,
        "password": password,
        "isp": normalize_isp(isp),
        "network_mode": normalize_network_mode(network_mode),
        "ssid": normalize_ssid(ssid),
        "log_disconnects": normalize_log_disconnects(log_disconnects),
    }
    _write_data(data)
    return data


def save_preferences(
    isp=None, network_mode=None, ssid=None, log_disconnects=None
):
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
        "log_disconnects": normalize_log_disconnects(
            current.get("log_disconnects", DEFAULT_LOG_DISCONNECTS)
            if log_disconnects is None else log_disconnects
        ),
    }
    _write_data(data)
    return data


def save_isp(isp):
    """Change operator selection only, preserving saved credentials."""
    current = load_settings()
    if not is_configured(current):
        raise ValueError("请先设置账号密码")
    return save_settings(
        current["account"],
        current["password"],
        isp,
        current.get("network_mode"),
        current.get("ssid"),
        current.get("log_disconnects"),
    )


def config_path():
    return CONFIG_PATH


# ------------------------- disconnect event log -------------------------
def disconnect_logging_enabled():
    return True


def ensure_disconnect_log_file():
    """Create the log file (with a short Chinese header) if missing."""
    folder = os.path.dirname(DISCONNECT_LOG_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    if not os.path.exists(DISCONNECT_LOG_PATH):
        try:
            with open(DISCONNECT_LOG_PATH, "x", encoding="utf-8") as f:
                f.write(DISCONNECT_LOG_HEADER)
        except FileExistsError:
            pass
    return DISCONNECT_LOG_PATH


def append_disconnect_event(detail, when=None):
    """Append one operator-disconnect event."""
    moment = when if when is not None else datetime.datetime.now()
    ts = moment.strftime("%Y-%m-%d %H:%M:%S")
    line = "%s  %s\n" % (ts, str(detail or "").strip())
    try:
        with _DISCONNECT_LOCK:
            ensure_disconnect_log_file()
            with open(DISCONNECT_LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line)
        return True
    except Exception:
        return False


def record_operator_disconnect(link, ip, extra=""):
    """Record a disconnect caused by the operator while the physical link stayed up.

    Callers only invoke this on an online -> offline transition while a usable
    wired/wireless link remains and the user did not explicitly stop/logout.
    """
    link_label = {"wired": "有线", "wifi": "无线"}.get(str(link), str(link or "未知"))
    detail = "运营商主动断开连接（网络链路正常：%s，IP %s；看门狗检测到外网不可达）" % (
        link_label,
        ip or "未知",
    )
    if extra:
        detail += "；" + str(extra)
    return append_disconnect_event(detail)


_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*(.*)$")


def read_disconnect_events(limit=300):
    """Return newest-first disconnect log rows for the browser table."""
    rows = []
    try:
        with open(DISCONNECT_LOG_PATH, "r", encoding="utf-8", errors="replace") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                match = _TS_RE.match(line)
                if match:
                    rows.append({"time": match.group(1), "detail": match.group(2).strip()})
                else:
                    rows.append({"time": "", "detail": line})
    except FileNotFoundError:
        return []
    except Exception:
        return []
    if limit and len(rows) > limit:
        rows = rows[-limit:]
    rows.reverse()
    return rows


# ------------------------- manual logout suppression -------------------------
def mark_manual_disconnect(reason="logout"):
    """Remember an explicit user logout so the daemon does not log it as operator kick."""
    try:
        folder = os.path.dirname(MANUAL_ACTION_MARKER)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(MANUAL_ACTION_MARKER, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "reason": str(reason or "")}, f)
        return True
    except Exception:
        return False


def manual_disconnect_recent(max_age=180.0):
    try:
        with open(MANUAL_ACTION_MARKER, "r", encoding="utf-8") as f:
            data = json.load(f)
        age = time.time() - float(data.get("ts") or 0)
        return 0 <= age <= float(max_age)
    except Exception:
        return False


# ------------------------- one-time legacy layout migration -------------------------
def migrate_legacy_layout():
    """Move old v2.2/v2.3 runtime files out of the EXE folder (frozen builds only).

    Copies the old settings file into the per-user data directory first, then
    best-effort cleans the app-generated files/profiles that used to clutter the
    EXE directory (for example the Desktop).  Existing environment overrides
    disable the migration.
    """
    if not getattr(sys, "frozen", False):
        return False
    if os.environ.get("CAMPUS_DATA_DIR") or os.environ.get("CAMPUS_SETTINGS_PATH"):
        return False
    try:
        if os.path.exists(MIGRATION_MARKER):
            return False
        os.makedirs(DATA_DIR, exist_ok=True)
        if not os.path.exists(CONFIG_PATH) and os.path.isfile(LEGACY_SETTINGS_PATH):
            try:
                with open(LEGACY_SETTINGS_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    tmp = CONFIG_PATH + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(loaded, f, ensure_ascii=False, indent=2)
                    os.replace(tmp, CONFIG_PATH)
            except Exception:
                pass
        for name in _LEGACY_RUNTIME_NAMES:
            path = os.path.join(BASE_DIR, name)
            if name == "campus_settings.json" and not os.path.exists(CONFIG_PATH):
                # Never delete the only copy of the user's settings.
                continue
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path, ignore_errors=True)
                elif os.path.exists(path):
                    os.remove(path)
            except Exception:
                pass
        with open(MIGRATION_MARKER, "w", encoding="ascii") as f:
            f.write("migrated\n")
        return True
    except Exception:
        return False


migrate_legacy_layout()