#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""重庆交通大学网络看门狗 · Linux 版（无图形界面，纯 Python 标准库）

用法：
  cqjtu-net-watchdog               查看状态（等同于 status）
  cqjtu-net-watchdog setup         交互设置账号、密码、运营商
  cqjtu-net-watchdog install       安装为 systemd 用户服务并立即启动
  cqjtu-net-watchdog status        查看运行与网络状态
  cqjtu-net-watchdog watch         终端实时状态面板（Ctrl+C 退出）
  cqjtu-net-watchdog logs -f       查看/跟踪日志
  cqjtu-net-watchdog logs --disconnect   查看运营商主动断线日志
  cqjtu-net-watchdog about         查看项目地址与文件位置
  cqjtu-net-watchdog logout        手动注销（不会记入运营商断线日志）
  cqjtu-net-watchdog start|stop|restart
  cqjtu-net-watchdog reconnect     手动恢复（chkstatus -> 条件注销 -> 动态 AC 登录 -> 验证网络）
  cqjtu-net-watchdog once          执行一次检测，离线则自动恢复
  cqjtu-net-watchdog uninstall     卸载 systemd 服务与命令（保留配置）
  cqjtu-net-watchdog run           前台运行看门狗（systemd 使用）
"""
import argparse
import getpass
import html
import json
import os
import random
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

APP_NAME = "重庆交通大学网络看门狗"
EDITION = "Linux 版"
VERSION = "2.10"
PROJECT_URL = "https://github.com/zyjdmmm/CQJTU-Net-Watchdog"
DISCONNECT_LOG_HEADER = "# 运营商主动断线日志（仅记录看门狗运行期间、网络链路正常但被运营商断开的时刻）\n"

PORTAL_HOST = "172.19.7.17"
PORTAL_URL = "http://172.19.7.17/"
CHKSTATUS_URL = "http://172.19.7.17/drcom/chkstatus?callback=dr1001&v=%d&lang=zh"
PROBE_204_URL = "http://connect.rom.miui.com/generate_204"
LOGOUT_ENDPOINT = "http://172.19.7.17:801/eportal/portal/logout"
LOGIN_ENDPOINT = "http://172.19.7.17:801/eportal/portal/login"
BAIDU_URL = "https://www.baidu.com/"
# Legacy Wi-Fi AC is ONLY a last-resort candidate when the current link is
# confirmed wireless; wired Ethernet never sends it.
LEGACY_WIFI_AC_IP = "172.30.20.254"
LEGACY_WIFI_AC_NAME = "Ruijie_Ac_e7b008"
DEFAULT_NETWORK_MODE = "auto"
NETWORK_MODES = ("auto", "wired", "wifi")
NETWORK_MODE_LABEL = {
    "auto": "自动（有线优先）",
    "wired": "仅限有线",
    "wifi": "仅限无线",
}
DEFAULT_WIFI_SSID = "cqjtu-wlan"

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
LOGIN_UA = UA + "|sw:1536|sh:864|dpr:1.0000000149011612"

CHECK_INTERVAL = 3.0
FAIL_RETRY_INTERVAL = 5.0
LOGIN_VERIFY_TIMEOUT = 25.0
LOGIN_RESULT_WAIT = 8.0
HTTP_TIMEOUT = 5.0
# Lightweight online probe strategy: generate_204 first (zero-byte 204),
# retry once after 0.6s before believing offline, Baidu HTTPS only as a
# fallback when the 204 probe fails for non-portal reasons.
LIGHT_PROBE_TIMEOUT = 2.0
ONLINE_CONFIRM_DELAY = 0.6
BAIDU_FALLBACK_TIMEOUT = 4.0
POST_LOGIN_VERIFY_TIMEOUT = 4.5
POST_LOGIN_PROBE_GAP = 0.55
_PORTAL_MARKERS = (
    "172.19.7.17", "a79.htm", "wlanacip", "wlanacname", "wlanuserip",
    "drcom", "eportal", "portal/login",
)

ISP_CHOICES = (
    ("telecom", "电信", "@telecom"),
    ("cmcc", "移动", "@cmcc"),
    ("unicom", "联通", "@unicom"),
    ("campus", "校园网", ""),
)
ISP_SUFFIX = {code: suffix for code, _label, suffix in ISP_CHOICES}
ISP_LABEL = {code: label for code, label, _suffix in ISP_CHOICES}
_ISP_ALIASES = {
    "telecom": "telecom", "电信": "telecom", "ct": "telecom",
    "cmcc": "cmcc", "移动": "cmcc",
    "unicom": "unicom", "联通": "unicom", "cu": "unicom",
    "campus": "campus", "none": "campus", "default": "campus",
    "校园网": "campus", "无后缀": "campus",
}
DEFAULT_ISP = "telecom"

HOME = Path.home()
CONFIG_DIR = Path(os.environ.get("CQJTU_WATCHDOG_CONFIG_DIR", HOME / ".config" / "cqjtu-net-watchdog"))
STATE_DIR = Path(os.environ.get("CQJTU_WATCHDOG_STATE_DIR", HOME / ".local" / "state" / "cqjtu-net-watchdog"))
CONFIG_FILE = CONFIG_DIR / "settings.json"
STATUS_FILE = STATE_DIR / "status.json"
LOG_FILE = STATE_DIR / "watchdog.log"
DISCONNECT_LOG_FILE = STATE_DIR / "disconnects.log"
MANUAL_ACTION_MARKER = STATE_DIR / "manual_disconnect.json"
LOCK_FILE = STATE_DIR / "watchdog.lock"
BIN_FILE = HOME / ".local" / "bin" / "cqjtu-net-watchdog"
SYSTEMD_DIR = HOME / ".config" / "systemd" / "user"
UNIT_NAME = "cqjtu-net-watchdog.service"
UNIT_FILE = SYSTEMD_DIR / UNIT_NAME

_SSL_CONTEXT = ssl._create_unverified_context()
_HTTP_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPSHandler(context=_SSL_CONTEXT),
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPSHandler(context=_SSL_CONTEXT),
    _NoRedirectHandler(),
)
_STOP = False


# --------------------------------------------------------------------------
# basic helpers
# --------------------------------------------------------------------------
def normalize_isp(isp):
    code = str(isp if isp is not None else "").strip().lower().lstrip("@")
    return _ISP_ALIASES.get(code, DEFAULT_ISP)


def isp_suffix(isp):
    return ISP_SUFFIX[normalize_isp(isp)]


def isp_label(isp):
    return ISP_LABEL[normalize_isp(isp)]


def normalize_network_mode(mode):
    value = str(mode if mode is not None else "").strip().lower()
    return value if value in NETWORK_MODES else DEFAULT_NETWORK_MODE


def normalize_ssid(ssid):
    return str(ssid if ssid is not None else "").strip() or DEFAULT_WIFI_SSID


def normalize_log_disconnects(value):
    """Operator disconnect logging is always on; no user toggle needed."""
    return True


def load_config():
    data = {}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, dict):
                data = loaded
    except Exception:
        data = {}
    return {
        "account": str(data.get("account") or "").strip(),
        "password": str(data.get("password") or ""),
        "isp": normalize_isp(data.get("isp")),
        "network_mode": normalize_network_mode(data.get("network_mode")),
        "ssid": normalize_ssid(data.get("ssid")),
        "log_disconnects": normalize_log_disconnects(data.get("log_disconnects")),
    }


def config_configured(cfg):
    return bool(str(cfg.get("account") or "").strip() and str(cfg.get("password") or ""))


def save_config(account, password, isp, network_mode=None, ssid=None, log_disconnects=None):
    account = str(account or "").strip()
    password = str(password or "")
    if not account:
        raise ValueError("账号不能为空")
    if not password:
        raise ValueError("密码不能为空")
    old = load_config()
    isp = normalize_isp(isp)
    data = {
        "account": account,
        "password": password,
        "isp": isp,
        "network_mode": normalize_network_mode(
            network_mode if network_mode is not None else old.get("network_mode")
        ),
        "ssid": normalize_ssid(ssid if ssid is not None else old.get("ssid")),
        "log_disconnects": normalize_log_disconnects(
            old.get("log_disconnects") if log_disconnects is None else log_disconnects
        ),
    }
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, CONFIG_FILE)
    return data


def _ensure_state_dir():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(STATE_DIR, 0o700)
    except Exception:
        pass


def log(msg):
    """Runtime log is ASCII/English to stay readable in any terminal."""
    line = "%s [%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), os.getpid(), msg)
    try:
        _ensure_state_dir()
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    if os.environ.get("CQJTU_WATCHDOG_VERBOSE") == "1":
        print(line, flush=True)


def now_iso(ts=None):
    return datetime.fromtimestamp(ts if ts is not None else time.time()).strftime("%Y-%m-%d %H:%M:%S")


def log_disconnect_event(detail, when=None):
    """Append one operator-disconnect event."""
    moment = when if when is not None else time.time()
    line = "%s  %s\n" % (now_iso(moment), str(detail or "").strip())
    try:
        _ensure_state_dir()
        if not DISCONNECT_LOG_FILE.exists():
            DISCONNECT_LOG_FILE.write_text(DISCONNECT_LOG_HEADER, encoding="utf-8")
        with open(DISCONNECT_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
        return True
    except Exception as exc:
        log("disconnect event log failed: %r" % (exc,))
        return False


def record_operator_disconnect(link, ip, extra=""):
    link_label = {"wired": "有线", "wifi": "无线"}.get(str(link), str(link or "未知"))
    detail = "运营商主动断开连接（网络链路正常：%s，IP %s；看门狗检测到外网不可达）" % (
        link_label,
        ip or "未知",
    )
    if extra:
        detail += "；" + str(extra)
    return log_disconnect_event(detail)


def mark_manual_disconnect(reason="logout"):
    """Remember an explicit user logout so the daemon does not log it as operator kick."""
    try:
        _ensure_state_dir()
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
        return 0 <= age <= max_age
    except Exception:
        return False


def run_cmd(args, timeout=8.0):
    try:
        p = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return p.returncode, (p.stdout or "").strip()
    except Exception as exc:
        return -1, str(exc)


def read_status():
    try:
        with open(STATUS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_status(runtime, **updates):
    state = dict(runtime)
    state.update(updates)
    state["pid"] = os.getpid()
    state["hostname"] = socket.gethostname()
    state["version"] = VERSION
    state["updated_at"] = time.time()
    state["updated_text"] = now_iso()
    _ensure_state_dir()
    tmp = STATUS_FILE.with_suffix(".json.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATUS_FILE)
    except Exception as exc:
        log("write_status failed: %r" % (exc,))
    return state


def pid_alive(pid):
    try:
        pid = int(pid)
        if pid <= 0:
            return False
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def notify(title, body, urgency="normal"):
    """Best-effort desktop popup; harmless on headless servers."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    exe = shutil.which("notify-send")
    if not exe:
        return False
    try:
        subprocess.Popen(
            [exe, "-a", APP_NAME, "-u", urgency, "-t", "8000", title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------
# Linux networking
# --------------------------------------------------------------------------
def _ip_usable(ip):
    try:
        parts = [int(x) for x in str(ip).split(".")]
        if len(parts) != 4 or any(p < 0 or p > 255 for p in parts):
            return False
    except Exception:
        return False
    if parts[0] in (0, 127, 169, 224, 255):
        return False
    if parts[0] == 198 and parts[1] in (18, 19):
        return False
    if parts[0] == 100 and 64 <= parts[1] <= 127:
        return False
    return True


_VIRTUAL_WORDS = (
    "tun", "utun", "tap", "clash", "mihomo", "meta", "tailscale", "wg", "zt",
    "docker", "br-", "veth", "virbr", "vbox", "vmnet", "hyper-v", "lo",
    "sing-box", "singbox", "wireguard", "openvpn", "ppp",
)


def _default_route_iface():
    rc, out = run_cmd(["ip", "-4", "route", "show", "default"], timeout=3.0)
    if rc != 0:
        return ""
    for line in out.splitlines():
        m = re.search(r"\bdev\s+(\S+)", line)
        if m:
            return m.group(1)
    return ""


def list_ipv4_interfaces():
    """Return [(iface, ip)] from `ip -4 -o addr show scope global`."""
    rc, out = run_cmd(["ip", "-4", "-o", "addr", "show", "scope", "global"], timeout=3.0)
    items = []
    if rc == 0:
        for line in out.splitlines():
            m = re.search(r"\binet\s+([0-9.]+)/\d+.*?\bdev\s+(\S+)", line)
            if m:
                items.append((m.group(2), m.group(1)))
    if items:
        return items
    # Fallback for minimal containers without iproute2.
    rc, out = run_cmd(["hostname", "-I"], timeout=3.0)
    if rc == 0:
        for token in out.split():
            if re.match(r"^\d+\.\d+\.\d+\.\d+$", token):
                items.append(("", token))
    return items


def _iface_kind(iface):
    lname = (iface or "").lower()
    if not lname or any(w in lname for w in _VIRTUAL_WORDS):
        return ""
    if any(lname.startswith(p) for p in ("wlan", "wlp", "wlx", "wifi", "wl")):
        return "wifi"
    if any(lname.startswith(p) for p in ("enp", "eth", "eno", "ens", "enx")):
        return "wired"
    return "other"


def resolve_network(cfg=None):
    """Resolve physical link according to network_mode: auto (wired first),
    wired (Ethernet only) or wifi (wireless only)."""
    cfg = cfg or {}
    mode = normalize_network_mode(cfg.get("network_mode"))
    default_iface = _default_route_iface()
    buckets = {"wired": [], "wifi": [], "other": []}
    for iface, ip in list_ipv4_interfaces():
        if not _ip_usable(ip):
            continue
        kind = _iface_kind(iface)
        if not kind:
            continue
        score = 0
        if default_iface and iface == default_iface:
            score += 30
        if kind == "wired":
            score += 50
        elif kind == "wifi":
            score += 40
        buckets[kind].append((score, iface, ip))
    for kind in buckets:
        buckets[kind].sort(key=lambda item: item[0], reverse=True)
    wired = buckets["wired"][0] if buckets["wired"] else None
    wifi = buckets["wifi"][0] if buckets["wifi"] else None
    other = buckets["other"][0] if buckets["other"] else None
    if mode == "wired":
        selected = wired
    elif mode == "wifi":
        selected = wifi
    else:
        selected = wired or wifi or other
    link = _iface_kind(selected[1]) if selected else "none"
    return {
        "mode": mode,
        "link": link or "none",
        "ip": selected[2] if selected else "",
        "adapter": (selected[1] if selected else ""),
        "wired_ip": wired[2] if wired else "",
        "wifi_ip": wifi[2] if wifi else "",
    }


def detect_local_ip(cfg=None):
    """Selected physical IPv4 (auto=wired first; virtual/TUN ranges rejected)."""
    ctx = resolve_network(cfg)
    if ctx.get("ip"):
        return ctx["ip"]
    if ctx.get("mode") == "wired":
        return ""
    # Last resort: UDP route lookup, still rejecting TUN fake-IP ranges.
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((PORTAL_HOST, 80))
            ip = s.getsockname()[0]
            if _ip_usable(ip):
                return ip
        finally:
            s.close()
    except Exception:
        pass
    return ""


def current_wifi_ssid():
    exe = shutil.which("iwgetid")
    if exe:
        rc, out = run_cmd([exe, "-r"], timeout=3.0)
        if rc == 0 and out:
            return out.strip()
    exe = shutil.which("nmcli")
    if exe:
        rc, out = run_cmd([exe, "-t", "-f", "ACTIVE,SSID", "device", "wifi"], timeout=4.0)
        if rc == 0:
            for line in out.splitlines():
                if line.startswith("yes:"):
                    return line.split(":", 1)[1].strip()
    return ""


def _wifi_radio_disabled():
    nmcli = shutil.which("nmcli")
    if not nmcli:
        return False
    rc, out = run_cmd([nmcli, "radio", "wifi"], timeout=4.0)
    if rc == 0 and out.strip().lower() in ("disabled", "off"):
        return True
    return False


def ensure_wifi_connected(ssid=None):
    """Bring up the configured SSID only when Wi-Fi radio is enabled."""
    target = normalize_ssid(ssid)
    wifi_ip = resolve_network({"network_mode": "wifi"}).get("wifi_ip") or ""
    cur = current_wifi_ssid()
    if wifi_ip and cur and cur.lower() == target.lower():
        return True
    if _wifi_radio_disabled():
        log("ensure_wifi: WLAN radio is disabled; skipping nmcli connect")
        return False
    nmcli = shutil.which("nmcli")
    if not nmcli:
        log("ensure_wifi: no usable WLAN IP and nmcli is unavailable")
        return False
    log("ensure_wifi: current ssid=%r; trying saved NetworkManager profile for %r" % (cur, target))
    rc, out = run_cmd([nmcli, "-t", "-f", "NAME,TYPE", "connection", "show"], timeout=5.0)
    if rc == 0:
        for line in out.splitlines():
            if ":" not in line:
                continue
            name, ctype = line.rsplit(":", 1)
            if "wireless" in ctype and name.strip().lower() == target.lower():
                rc2, out2 = run_cmd([nmcli, "connection", "up", name.strip()], timeout=15.0)
                log("ensure_wifi: nmcli connection up %r rc=%s out=%s" % (name.strip(), rc2, out2[:160]))
                if rc2 == 0:
                    return bool(resolve_network({"network_mode": "wifi"}).get("wifi_ip"))
    rc, out = run_cmd([nmcli, "device", "wifi", "connect", target], timeout=18.0)
    log("ensure_wifi: nmcli device wifi connect rc=%s out=%s" % (rc, out[:160]))
    return rc == 0 and bool(resolve_network({"network_mode": "wifi"}).get("wifi_ip"))


# --------------------------------------------------------------------------
# portal HTTP helpers
# --------------------------------------------------------------------------
def http_get_response(url, timeout=HTTP_TIMEOUT, referer=None, follow_redirects=True):
    """HTTP GET with mandatory ProxyHandler({}); returns status/headers/location/body."""
    headers = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Encoding": "identity",
        "Connection": "close",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    opener = _HTTP_OPENER if follow_redirects else _NO_REDIRECT_OPENER
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read(200000).decode("utf-8", "replace")
            hdrs = dict(resp.headers.items())
            return {
                "status": getattr(resp, "status", 200),
                "headers": hdrs,
                "location": hdrs.get("Location") or hdrs.get("location") or "",
                "body": body,
                "error": "",
            }
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(200000).decode("utf-8", "replace")
        except Exception:
            body = ""
        hdrs = dict(exc.headers.items()) if exc.headers else {}
        return {
            "status": exc.code,
            "headers": hdrs,
            "location": hdrs.get("Location") or hdrs.get("location") or "",
            "body": body,
            "error": "",
        }
    except Exception as exc:
        return {"status": 0, "headers": {}, "location": "", "body": "", "error": repr(exc)}


def http_get(url, timeout=HTTP_TIMEOUT, referer=None):
    res = http_get_response(url, timeout=timeout, referer=referer)
    return res["status"], (res["body"] or res["error"])


def baidu_reachable(timeout=BAIDU_FALLBACK_TIMEOUT):
    res = http_get_response(BAIDU_URL, timeout=timeout)
    return res["status"] == 200 and "baidu" in (res["body"] or "").lower()


def probe_online_light(timeout=LIGHT_PROBE_TIMEOUT):
    """Cheap online probe via generate_204 (no redirects, no proxy)."""
    res = http_get_response(PROBE_204_URL, timeout=timeout, follow_redirects=False)
    status = int(res.get("status") or 0)
    location = str(res.get("location") or "")
    body = str(res.get("body") or "")
    text = (location + "\n" + body).lower()
    portal = bool(status and status != 204 and any(m in text for m in _PORTAL_MARKERS))
    return {"online": status == 204, "portal": portal, "status": status}


def check_online(timeout=HTTP_TIMEOUT):
    """Resilient online check: 204 -> confirm retry -> rare Baidu fallback."""
    probe_timeout = min(LIGHT_PROBE_TIMEOUT, max(0.8, float(timeout)))
    first = probe_online_light(timeout=probe_timeout)
    if first["online"]:
        return True
    time.sleep(ONLINE_CONFIRM_DELAY)
    second = probe_online_light(timeout=probe_timeout)
    if second["online"]:
        return True
    if first["portal"] and second["portal"]:
        return False
    return baidu_reachable(timeout=BAIDU_FALLBACK_TIMEOUT)


def verify_online_after_login(timeout_seconds=POST_LOGIN_VERIFY_TIMEOUT):
    """Poll generate_204 after a login attempt; Baidu only as final fallback."""
    deadline = time.time() + max(0.6, float(timeout_seconds))
    had_non_portal_failure = False
    while True:
        remaining = max(0.5, deadline - time.time())
        probe = probe_online_light(timeout=min(LIGHT_PROBE_TIMEOUT, remaining))
        if probe["online"]:
            return True
        if not probe["portal"]:
            had_non_portal_failure = True
        remaining = deadline - time.time()
        if remaining <= 0.05:
            break
        time.sleep(min(POST_LOGIN_PROBE_GAP, remaining))
    if had_non_portal_failure and float(timeout_seconds) >= 3.0:
        return baidu_reachable(timeout=3.0)
    return False


def redact_url(url):
    s = re.sub(r"(user_password|password|upass)=([^&]*)", r"\1=***", str(url), flags=re.I)
    return re.sub(r"(user_account)=([^&]*)", r"\1=***", s, flags=re.I)


def parse_jsonp(text):
    s = (text or "").strip()
    try:
        start = s.find("{")
        end = s.rfind("}")
        if start >= 0 and end > start:
            return json.loads(s[start:end + 1])
    except Exception:
        pass
    return {}


def response_summary(text):
    obj = parse_jsonp(text)
    if obj:
        return "result=%s msg=%s" % (obj.get("result"), str(obj.get("msg", ""))[:120])
    return "body=%s" % (text or "")[:120].replace("\n", " ")


def _valid_ipv4(ip):
    try:
        parts = [int(x) for x in str(ip).strip().split(".")]
    except Exception:
        return False
    return len(parts) == 4 and all(0 <= p <= 255 for p in parts) and ip != "0.0.0.0"


def portal_reachable(timeout=2.5):
    res = http_get_response(PORTAL_URL, timeout=timeout, follow_redirects=False)
    return res["status"] > 0, res


def extract_portal_context(location, body):
    """Extract wlanacip / wlanacname / wlanuserip from Location or page body."""
    result = {"ac_ip": "", "ac_name": "", "user_ip": "", "source": ""}
    key_map = {"wlanacip": "ac_ip", "wlanacname": "ac_name", "wlanuserip": "user_ip"}
    pair_re = re.compile(
        r"(?i)[\"']?\b(wlanacip|wlanacname|wlanuserip)\b[\"']?\s*[:=]\s*[\"']?"
        r"([^&\"'\s<>?#\\,;]+)"
    )
    input_tag_re = re.compile(
        r"(?is)<input\b[^>]*\bname\s*=\s*[\"']?(wlanacip|wlanacname|wlanuserip)[\"']?"
        r"[^>]*\bvalue\s*=\s*[\"']?([^\"'\s>]+)"
    )
    for source_name, raw_text in (("location", location or ""), ("body", body or "")):
        if not raw_text:
            continue
        text = html.unescape(urllib.parse.unquote(str(raw_text)))
        text = text.replace("&amp;", "&").replace("\\/", "/").replace("\\u0026", "&")
        for key, value in pair_re.findall(text):
            field = key_map[key.lower()]
            if not result[field]:
                result[field] = html.unescape(urllib.parse.unquote(value)).strip()
        for key, value in input_tag_re.findall(text):
            field = key_map[key.lower()]
            if not result[field]:
                result[field] = html.unescape(urllib.parse.unquote(value)).strip()
        if any((result["ac_ip"], result["ac_name"], result["user_ip"])) and not result["source"]:
            result["source"] = source_name
    if result["ac_ip"] and not _valid_ipv4(result["ac_ip"]):
        result["ac_ip"] = ""
    if result["user_ip"] and not _valid_ipv4(result["user_ip"]):
        result["user_ip"] = ""
    if result["ac_name"]:
        result["ac_name"] = re.split(r"[<>\"'\\\s]", result["ac_name"], maxsplit=1)[0][:128]
    return result


def probe_portal_context(timeout=3.0):
    """No-redirect probe of generate_204 and the portal root page."""
    out = {
        "ac_ip": "", "ac_name": "", "user_ip": "", "source": "",
        "probe_status": 0, "portal_status": 0, "probe_location": "",
    }
    probe = http_get_response(PROBE_204_URL, timeout=timeout, follow_redirects=False)
    out["probe_status"] = probe["status"]
    out["probe_location"] = probe["location"]
    ctx1 = extract_portal_context(probe["location"], probe["body"])
    for key in ("ac_ip", "ac_name", "user_ip", "source"):
        if ctx1.get(key) and not out.get(key):
            out[key] = ctx1[key]
    portal = http_get_response(PORTAL_URL, timeout=timeout, follow_redirects=False)
    out["portal_status"] = portal["status"]
    ctx2 = extract_portal_context(portal["location"], portal["body"])
    for key in ("ac_ip", "ac_name", "user_ip"):
        if ctx2.get(key) and not out.get(key):
            out[key] = ctx2[key]
            if not out.get("source"):
                out["source"] = "portal_" + (ctx2.get("source") or "body")
    return out


def build_ac_candidates(cfg, portal_ctx=None, wireless=False):
    """manual override -> dynamic portal AC -> empty (wired direct) -> legacy Wi-Fi only."""
    cfg = cfg or {}
    portal_ctx = portal_ctx or {}
    out = []
    seen = set()

    def add(ip, name, source):
        ip = str(ip or "").strip()
        name = str(name or "").strip()
        if (ip, name) in seen:
            return
        seen.add((ip, name))
        out.append((ip, name, source))

    if portal_ctx.get("ac_ip") or portal_ctx.get("ac_name"):
        add(portal_ctx.get("ac_ip"), portal_ctx.get("ac_name"), "portal")
    add("", "", "empty")
    if wireless:
        add(LEGACY_WIFI_AC_IP, LEGACY_WIFI_AC_NAME, "legacy_wifi")
    return out


def parse_chkstatus_body(text):
    obj = parse_jsonp(text)
    parsed = bool(obj)
    account = str(obj.get("uid") or "").strip() if parsed else ""
    ip = str(obj.get("v4ip") or obj.get("v46ip") or "").strip() if parsed else ""
    if not _valid_ipv4(ip):
        ip = ""
    result = obj.get("result") if parsed else None
    flow = obj.get("flow") if parsed else None
    seconds = obj.get("time") if parsed else None
    if flow == 4294967295:
        flow = None
    if seconds == 4294967295:
        seconds = None
    return {
        "parsed": parsed,
        "online": bool(parsed and result == 1 and (account or ip)),
        "result": result,
        "ip": ip,
        "account": account,
        "used_flow": flow,
        "online_seconds": seconds,
    }


def query_chkstatus(timeout=4.0):
    res = http_get_response(CHKSTATUS_URL % random.randint(1000, 9999), timeout=timeout, follow_redirects=False)
    parsed = parse_chkstatus_body(res["body"])
    parsed["http_status"] = res["status"]
    parsed["error"] = res["error"]
    return parsed


def mask_account(account):
    text = str(account or "")
    if not text:
        return ""
    if "@" in text:
        name, domain = text.split("@", 1)
        return (name[:4] + "***@" + domain) if len(name) > 4 else ("***@" + domain)
    return text[:4] + "***" if len(text) > 4 else "***"


def manual_page_url(ip, ac_ip="", ac_name=""):
    return "http://%s/a79.htm?wlanuserip=%s&wlanacip=%s&wlanacname=%s" % (
        PORTAL_HOST,
        urllib.parse.quote(str(ip or ""), safe=""),
        urllib.parse.quote(str(ac_ip or ""), safe=""),
        urllib.parse.quote(str(ac_name or ""), safe=""),
    )


def build_logout_url(ip, ac_ip="", ac_name=""):
    params = [
        ("callback", "dr%d" % random.randint(1001, 1999)),
        ("login_method", "1"),
        ("user_account", "drcom"),
        ("user_password", "123"),
        ("ac_logout", "1"),
        ("register_mode", "1"),
        ("wlan_user_ip", ip),
        ("wlan_user_ipv6", ""),
        ("wlan_vlan_id", "1"),
        ("wlan_user_mac", "000000000000"),
        ("wlan_ac_ip", ac_ip or ""),
        ("wlan_ac_name", ac_name or ""),
        ("jsVersion", "4.2.2"),
        ("v", str(random.randint(500, 9999))),
        ("lang", "zh"),
    ]
    return LOGOUT_ENDPOINT + "?" + urllib.parse.urlencode(params)


def build_login_url(cfg, ip, ac_ip="", ac_name=""):
    account = str(cfg.get("account") or "").strip()
    password = str(cfg.get("password") or "")
    if not account or not password:
        raise ValueError("account/password not configured")
    suffix = isp_suffix(cfg.get("isp"))
    params = [
        ("callback", "dr1006"),
        ("login_method", "1"),
        ("user_account", ",0,%s%s" % (account, suffix)),
        ("user_password", password),
        ("wlan_user_ip", ip),
        ("wlan_user_ipv6", ""),
        ("wlan_user_mac", "000000000000"),
        ("wlan_vlan_id", "0"),
        ("wlan_ac_ip", ac_ip or ""),
        ("wlan_ac_name", ac_name or ""),
        ("mac_type", "0"),
        ("UA", LOGIN_UA),
        ("jsVersion", "4.2.2"),
        ("terminal_type", "1"),
        ("lang", "zh-cn"),
        ("v", str(random.randint(500, 9999))),
        ("lang", "zh"),
    ]
    return LOGIN_ENDPOINT + "?" + urllib.parse.urlencode(params, safe="")


def portal_logout(ip, ac_ip="", ac_name=""):
    url = build_logout_url(ip, ac_ip, ac_name)
    log("logout request: ip=%s ac_ip=%s" % (ip, ac_ip or "(empty)"))
    status, body = http_get(url, timeout=8.0, referer=PORTAL_URL)
    ok = status == 200 and parse_jsonp(body).get("result") == 1
    log("logout response: http=%s %s" % (status, response_summary(body)))
    return ok


def portal_login(cfg, ip, ac_ip="", ac_name=""):
    try:
        url = build_login_url(cfg, ip, ac_ip, ac_name)
    except ValueError as exc:
        log("login skipped: %s" % exc)
        return 0, "", {}
    log("login request: %s" % redact_url(url))
    status, body = http_get(url, timeout=10.0, referer=manual_page_url(ip, ac_ip, ac_name))
    obj = parse_jsonp(body)
    log("login response: http=%s %s" % (status, response_summary(body)))
    return status, body, obj


def prepare_network(cfg):
    """auto (wired first) / wired / wifi; never forces Wi-Fi in wired mode and
    skips nmcli when wired is usable, target Wi-Fi is attached, or portal is
    already reachable."""
    ctx = resolve_network(cfg)
    mode = ctx.get("mode")
    if mode == "wired":
        log("prepare_network: mode=wired link=%s ip=%s; WLAN connect skipped" % (
            ctx.get("link"), ctx.get("ip") or "-"))
        return ctx
    if ctx.get("wired_ip"):
        log("prepare_network: wired Ethernet IP=%s available; skipping WLAN connect" % ctx["wired_ip"])
        return ctx
    target = normalize_ssid(cfg.get("ssid"))
    if ctx.get("wifi_ip"):
        cur = current_wifi_ssid()
        if (not cur or cur.lower() == target.lower()) and cur:
            log("prepare_network: Wi-Fi already connected SSID=%s; skipping WLAN connect" % cur)
            return ctx
    reachable, res = portal_reachable()
    if reachable and ctx.get("wifi_ip"):
        log("prepare_network: portal HTTP %s reachable; skipping WLAN connect" % res.get("status"))
        return ctx
    ok = ensure_wifi_connected(target)
    ctx = resolve_network(cfg)
    log("prepare_network: WLAN ensure ok=%s link=%s ip=%s" % (ok, ctx.get("link"), ctx.get("ip") or "-"))
    return ctx


_CONFLICT_RE = re.compile(
    r"(已在线|已经在线|在线中|会话冲突|重复登录|账号已.*登录|终端.*在线|max.*online|already online|session conflict|multiple.*login|account.*online)",
    re.I,
)


def recover_once(cfg, log_prefix="recover"):
    """chkstatus -> conditional logout only for fake-online -> dynamic AC login -> verify 204."""
    begin = time.time()
    ctx = prepare_network(cfg)
    portal_ctx = {}
    ip = ctx.get("ip") or ""
    if not ip:
        portal_ctx = probe_portal_context()
        ip = portal_ctx.get("user_ip") or ""
    if not ip:
        log("%s: aborted, no usable local IP or portal wlanuserip" % log_prefix)
        return False
    wireless = ctx.get("link") == "wifi"
    log("%s: mode=%s link=%s ip=%s isp=%s suffix=%r" % (
        log_prefix, ctx.get("mode"), ctx.get("link"), ip,
        normalize_isp(cfg.get("isp")), isp_suffix(cfg.get("isp"))))

    chk = query_chkstatus()
    if chk.get("parsed"):
        log("%s: chkstatus online=%s ip=%s account=%s flow=%s time=%s" % (
            log_prefix, chk.get("online"), chk.get("ip") or "-",
            mask_account(chk.get("account")) or "-", chk.get("used_flow"), chk.get("online_seconds")))
    else:
        log("%s: chkstatus unavailable http=%s" % (log_prefix, chk.get("http_status")))

    if not portal_ctx:
        portal_ctx = probe_portal_context()
    log("%s: portal probe http204=%s portal=%s ac_ip=%s ac_name=%s user_ip=%s source=%s" % (
        log_prefix, portal_ctx.get("probe_status"), portal_ctx.get("portal_status"),
        portal_ctx.get("ac_ip") or "(none)", portal_ctx.get("ac_name") or "(none)",
        portal_ctx.get("user_ip") or "(none)", portal_ctx.get("source") or "-"))

    fake_online = bool(chk.get("parsed") and chk.get("online"))
    logged_out = False
    if fake_online:
        log("%s: portal reports ONLINE but internet unreachable -> fake session, logout first" % log_prefix)
        try:
            portal_logout(ip, portal_ctx.get("ac_ip") or "", portal_ctx.get("ac_name") or "")
            logged_out = True
        except Exception as exc:
            log("%s: logout exception %r" % (log_prefix, exc))
        time.sleep(0.4)
        portal_ctx = probe_portal_context()
    else:
        log("%s: portal reports OFFLINE/unknown -> direct login without logout" % log_prefix)

    candidates = build_ac_candidates(cfg, portal_ctx, wireless)
    log("%s: AC candidates (%s): %s" % (
        log_prefix, "wireless" if wireless else "wired/non-wireless",
        ", ".join("#%d[%s ac_ip=%s ac_name=%s]" % (
            i + 1, src, aip or "(empty)", aname or "(empty)")
            for i, (aip, aname, src) in enumerate(candidates))))

    deadline = begin + LOGIN_VERIFY_TIMEOUT
    for ac_ip, ac_name, source in candidates:
        if time.time() >= deadline:
            break
        log("%s: trying AC candidate source=%s ac_ip=%s ac_name=%s" % (
            log_prefix, source, ac_ip or "(empty)", ac_name or "(empty)"))
        status, body, obj = portal_login(cfg, ip, ac_ip, ac_name)
        conflict = bool(_CONFLICT_RE.search(str(obj.get("msg", "")) + " " + str(body)[:400]))
        if conflict and not logged_out:
            log("%s: session conflict detected -> logout once then retry same candidate" % log_prefix)
            try:
                portal_logout(ip, ac_ip, ac_name)
                logged_out = True
            except Exception as exc:
                log("%s: logout exception %r" % (log_prefix, exc))
            time.sleep(0.4)
            status, body, obj = portal_login(cfg, ip, ac_ip, ac_name)
        wait = POST_LOGIN_VERIFY_TIMEOUT if obj.get("result") == 1 else 1.0
        verify_for = min(wait, max(0.5, deadline - time.time()))
        if verify_online_after_login(verify_for):
            log("%s: SUCCESS - network reachable via 204 probe (source=%s ac_ip=%s)" % (
                log_prefix, source, ac_ip or "(empty)"))
            return True
    if check_online(timeout=4.0):
        log("%s: SUCCESS - network reachable" % log_prefix)
        return True
    log("%s: FAILED - network still unreachable after %.0fs" % (log_prefix, LOGIN_VERIFY_TIMEOUT))
    return False


# --------------------------------------------------------------------------
# daemon
# --------------------------------------------------------------------------
def _acquire_lock():
    _ensure_state_dir()
    try:
        import fcntl
    except Exception:
        return None
    fh = open(LOCK_FILE, "a+", encoding="utf-8")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except Exception:
        fh.close()
        return None
    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    return fh


def _handle_signal(_signum, _frame):
    global _STOP
    _STOP = True


def run_daemon():
    global _STOP
    _STOP = False
    lock = _acquire_lock()
    if lock is None:
        print("看门狗已经在运行（或状态目录不可写），无需重复启动。")
        return 1
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    started = time.time()
    runtime = {
        "state": "starting",
        "label": "启动中",
        "online": False,
        "local_ip": "",
        "last_check": None,
        "last_check_text": "--",
        "last_success": None,
        "last_success_text": "--",
        "last_error": "",
        "outage_since": None,
        "recovered_at": None,
        "recoveries": 0,
        "started_at": started,
        "started_text": now_iso(started),
        "isp": DEFAULT_ISP,
        "isp_label": isp_label(DEFAULT_ISP),
        "network_mode": DEFAULT_NETWORK_MODE,
        "network_mode_label": NETWORK_MODE_LABEL[DEFAULT_NETWORK_MODE],
        "link": "none",
        "account_configured": False,
    }
    write_status(runtime)
    log("watchdog daemon started (version=%s)" % VERSION)

    outage_announced = False
    outage_since = None
    last_logged_state = None

    while not _STOP:
        loop_start = time.time()
        cfg = load_config()
        runtime["isp"] = cfg["isp"]
        runtime["isp_label"] = isp_label(cfg["isp"])
        runtime["network_mode"] = cfg["network_mode"]
        runtime["network_mode_label"] = NETWORK_MODE_LABEL[cfg["network_mode"]]
        runtime["account_configured"] = config_configured(cfg)
        if not config_configured(cfg):
            if last_logged_state != "unconfigured":
                log("account not configured; run 'cqjtu-net-watchdog setup'")
                last_logged_state = "unconfigured"
            write_status(
                runtime,
                state="unconfigured",
                label="未配置账号",
                online=False,
                local_ip=resolve_network(cfg).get("ip") or "",
                last_check=time.time(),
                last_check_text=now_iso(),
                last_error="请先运行 cqjtu-net-watchdog setup 配置账号密码",
            )
            time.sleep(2.0)
            continue

        ctx = resolve_network(cfg)
        ip = ctx.get("ip") or ""
        online = check_online(timeout=HTTP_TIMEOUT)
        checked_at = time.time()
        runtime["local_ip"] = ip
        runtime["link"] = ctx.get("link") or "none"
        runtime["last_check"] = checked_at
        runtime["last_check_text"] = now_iso(checked_at)

        if online:
            if outage_announced or outage_since is not None:
                runtime["recoveries"] = int(runtime.get("recoveries") or 0) + 1
                runtime["recovered_at"] = now_iso(checked_at)
                notify("网络已恢复", "校园网已重新连接，现在可以正常上网。", "normal")
                log("network RECOVERED; network reachable; ip=%s" % ip)
                outage_announced = False
                outage_since = None
                last_logged_state = "online"
            elif last_logged_state != "online":
                log("network ONLINE ip=%s" % ip)
                last_logged_state = "online"
            runtime["last_success"] = checked_at
            runtime["last_success_text"] = now_iso(checked_at)
            runtime["outage_since"] = None
            runtime["last_error"] = ""
            write_status(
                runtime,
                state="online",
                label="在线",
                online=True,
                last_error="",
                outage_since=None,
            )
            sleep_for = CHECK_INTERVAL
        else:
            # Only an online -> offline transition while the physical link
            # remains usable is treated as an operator-side disconnect.
            # Physical link loss (user unplugged/turned off Wi-Fi) and explicit
            # user logout / service stop are never recorded.
            if last_logged_state == "online":
                link = ctx.get("link") or "none"
                if link in ("wired", "wifi") and ip and not manual_disconnect_recent():
                    if record_operator_disconnect(link, ip):
                        log("operator disconnect event recorded: link=%s ip=%s" % (link, ip))
                elif manual_disconnect_recent():
                    log("offline after explicit user logout; not recorded as operator disconnect")
                else:
                    log("offline without usable physical link; not recorded as operator disconnect (link=%s ip=%s)" % (link, ip or "-"))
            if outage_since is None:
                outage_since = checked_at
            runtime["outage_since"] = now_iso(outage_since)
            if not outage_announced:
                outage_announced = True
                notify("网络已断开", "检测到校园网断开，正在自动重连…", "critical")
                log("network OFFLINE ip=%s; starting auto recovery" % ip)
            else:
                log("network still offline ip=%s; retrying recovery" % ip)
            last_logged_state = "recovering"
            write_status(
                runtime,
                state="recovering",
                label="正在恢复",
                online=False,
                outage_since=now_iso(outage_since),
                last_error="",
            )
            ok = recover_once(cfg, "recover")
            if ok:
                done_at = time.time()
                runtime["recoveries"] = int(runtime.get("recoveries") or 0) + 1
                runtime["recovered_at"] = now_iso(done_at)
                runtime["last_success"] = done_at
                runtime["last_success_text"] = now_iso(done_at)
                runtime["last_check"] = done_at
                runtime["last_check_text"] = now_iso(done_at)
                runtime["outage_since"] = None
                runtime["last_error"] = ""
                notify("网络已恢复", "校园网已重新连接，现在可以正常上网。", "normal")
                outage_announced = False
                outage_since = None
                last_logged_state = "online"
                write_status(
                    runtime,
                    state="online",
                    label="在线",
                    online=True,
                    outage_since=None,
                    last_error="",
                )
                sleep_for = CHECK_INTERVAL
            else:
                runtime["last_error"] = "自动重连失败，将继续重试"
                write_status(
                    runtime,
                    state="offline",
                    label="已断开",
                    online=False,
                    outage_since=now_iso(outage_since),
                    last_error=runtime["last_error"],
                )
                sleep_for = FAIL_RETRY_INTERVAL

        # Interruptible sleep so stop/restart is immediate.
        end_sleep = loop_start + sleep_for
        while not _STOP and time.time() < end_sleep:
            time.sleep(min(0.25, max(0.0, end_sleep - time.time())))

    write_status(runtime, state="stopped", label="已停止", online=False)
    log("watchdog daemon stopped")
    try:
        lock.close()
    except Exception:
        pass
    return 0


# --------------------------------------------------------------------------
# CLI commands
# --------------------------------------------------------------------------
COLORS = {
    "green": "\033[92m", "red": "\033[91m", "yellow": "\033[93m",
    "gray": "\033[90m", "cyan": "\033[96m", "bold": "\033[1m", "reset": "\033[0m",
}


def _c(text, color, enabled):
    return "%s%s%s" % (COLORS.get(color, ""), text, COLORS["reset"]) if enabled else text


def _fmt_duration(seconds):
    try:
        seconds = int(max(0, seconds))
    except Exception:
        return "--"
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return "%02d:%02d:%02d" % (h, m, s)


def _service_active_state():
    if not shutil.which("systemctl"):
        return ""
    rc, out = run_cmd(["systemctl", "--user", "is-active", UNIT_NAME], timeout=3.0)
    return out.strip() if rc == 0 or out else ""


def cmd_status(_args=None):
    color = sys.stdout.isatty()
    st = read_status()
    active = _service_active_state()
    pid = st.get("pid")
    running = bool(st) and pid_alive(pid)
    cfg = load_config()
    configured = config_configured(cfg)

    print()
    print(_c("  %s · %s %s" % (APP_NAME, EDITION, VERSION), "bold", color))
    print(_c("  " + "─" * 46, "gray", color))
    if running:
        age = time.time() - float(st.get("started_at") or time.time())
        print("  服务状态   %s 正在运行  PID %s  已运行 %s" % (
            _c("●", "green", color), pid, _fmt_duration(age)))
    else:
        print("  服务状态   %s 未运行%s" % (
            _c("○", "gray", color),
            "（上次进程已退出）" if st else "",
        ))

    state = st.get("state") if running else "stopped"
    if not running:
        state_text = _c("○ 未运行", "gray", color)
    elif state == "online":
        state_text = _c("● 在线", "green", color)
    elif state == "recovering":
        state_text = _c("● 正在恢复", "yellow", color)
    elif state == "offline":
        state_text = _c("● 已断开", "red", color)
    elif state == "unconfigured":
        state_text = _c("● 未配置账号", "yellow", color)
    else:
        state_text = _c("● 启动中", "cyan", color)
    print("  网络状态   %s" % state_text)

    if running:
        stale = time.time() - float(st.get("updated_at") or time.time())
        if stale > 20:
            print("  更新时间   %s（已 %d 秒未更新，程序可能卡住）" % (
                st.get("updated_text", "--"), int(stale)))
        ip = st.get("local_ip") or "--"
        print("  本机 IP    %s" % ip)
        print("  网络模式   %s（当前链路：%s）" % (
            NETWORK_MODE_LABEL.get(cfg["network_mode"], cfg["network_mode"]),
            st.get("link") or "--"))
        print("  运营商     %s" % isp_label(cfg["isp"]))
        print("  最近检测   %s" % st.get("last_check_text", "--"))
        print("  最近在线   %s" % st.get("last_success_text", "--"))
        if st.get("recovered_at"):
            print("  最近恢复   %s" % st.get("recovered_at"))
        print("  自动恢复   %s 次" % st.get("recoveries", 0))
        if st.get("outage_since"):
            print("  断开开始   %s" % st.get("outage_since"))
        if st.get("last_error"):
            print("  提示       %s" % st.get("last_error"))
    else:
        if configured:
            print("  网络模式   %s" % NETWORK_MODE_LABEL.get(cfg["network_mode"], cfg["network_mode"]))
            print("  运营商     %s" % isp_label(cfg["isp"]))
            print("  启动方式   cqjtu-net-watchdog start   或   cqjtu-net-watchdog install")
        else:
            print("  配置状态   %s" % _c("尚未配置账号密码", "yellow", color))
            print("  下一步     cqjtu-net-watchdog setup   （填写账号、密码和运营商）")
        if active == "active" and not running:
            print("  提示       systemd 显示服务为 active，但状态文件未更新；可运行 logs 查看日志")
        elif active == "failed":
            print("  提示       systemd 服务处于 failed；可运行 logs 查看原因")
    print("  状态文件   %s" % STATUS_FILE)
    print("  日志文件   %s" % LOG_FILE)
    print("  断线日志   %s（默认开启）" % DISCONNECT_LOG_FILE)
    print("  项目地址   %s" % PROJECT_URL)
    if configured and active != "active" and not running:
        print(_c("  提示：运行 cqjtu-net-watchdog install 可安装为 systemd 用户服务并开机自启。", "gray", color))
    print()
    return 0


def cmd_watch(_args):
    color = sys.stdout.isatty()
    try:
        while True:
            if color:
                sys.stdout.write("\033[H\033[J")
            cmd_status()
            print(_c("  实时刷新中，每 1 秒更新；按 Ctrl+C 退出。", "gray", color))
            sys.stdout.flush()
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\n已退出实时状态面板。")
    return 0


def _pick_isp_interactive(current):
    print("请选择运营商（与学校门户登录页一致）：")
    codes = [c for c, _l, _s in ISP_CHOICES]
    default_idx = codes.index(normalize_isp(current)) + 1
    for i, (code, label, _suffix) in enumerate(ISP_CHOICES, 1):
        mark = "*" if code == normalize_isp(current) else " "
        print("  %s %d. %s" % (mark, i, label))
    raw = input("输入序号 [直接回车=%d]：" % default_idx).strip()
    if not raw:
        return normalize_isp(current)
    if raw.isdigit() and 1 <= int(raw) <= len(ISP_CHOICES):
        return ISP_CHOICES[int(raw) - 1][0]
    return normalize_isp(raw)


def _pick_network_mode_interactive(current):
    print("请选择网络模式：")
    codes = list(NETWORK_MODES)
    default_idx = codes.index(normalize_network_mode(current)) + 1
    for i, code in enumerate(codes, 1):
        mark = "*" if code == normalize_network_mode(current) else " "
        print("  %s %d. %s" % (mark, i, NETWORK_MODE_LABEL[code]))
    raw = input("输入序号 [直接回车=%d]：" % default_idx).strip()
    if not raw:
        return normalize_network_mode(current)
    if raw.isdigit() and 1 <= int(raw) <= len(codes):
        return codes[int(raw) - 1]
    return normalize_network_mode(raw)


def _ask_yes_no(prompt, current=True):
    default_text = "Y/n" if current else "y/N"
    raw = input("%s [%s，直接回车=%s]：" % (prompt, default_text, "开启" if current else "关闭")).strip().lower()
    if not raw:
        return bool(current)
    if raw in ("y", "yes", "1", "true", "on", "是", "开启", "开"):
        return True
    if raw in ("n", "no", "0", "false", "off", "否", "关闭", "关"):
        return False
    return bool(current)


def cmd_setup(_args):
    old = load_config()
    print("配置 %s（仅保存在本机 %s，权限 600）" % (APP_NAME, CONFIG_FILE))
    acc = input("校园网账号（教工号或学号）%s：" % ((" [%s]" % old["account"]) if old["account"] else "")).strip()
    if not acc:
        acc = old["account"]
    if old["password"]:
        pwd = getpass.getpass("上网密码（初始密码为身份证后6位）[直接回车保持原密码]：")
        if not pwd:
            pwd = old["password"]
    else:
        pwd = getpass.getpass("上网密码（初始密码为身份证后6位）：")
    isp = _pick_isp_interactive(old["isp"])
    network_mode = _pick_network_mode_interactive(old["network_mode"])
    ssid = old["ssid"]
    if network_mode in ("auto", "wifi"):
        raw = input("Wi-Fi 名称 SSID [直接回车=%s]：" % old["ssid"]).strip()
        ssid = normalize_ssid(raw or old["ssid"])
    try:
        save_config(acc, pwd, isp, network_mode, ssid, True)
    except ValueError as exc:
        print("保存失败：%s" % exc)
        return 1
    print("已保存：账号 %s，运营商 %s，网络模式 %s，SSID %s，断线日志默认开启。" % (
        acc, isp_label(isp), NETWORK_MODE_LABEL.get(network_mode, network_mode), ssid))
    if shutil.which("systemctl") and UNIT_FILE.exists():
        rc, _out = run_cmd(["systemctl", "--user", "restart", UNIT_NAME], timeout=8.0)
        print("已重启 systemd 服务（rc=%s）。" % rc)
    print("下一步：运行 cqjtu-net-watchdog install 安装并启动，或 start 启动。")
    return 0


def _unit_text():
    script = str(BIN_FILE)
    return """[Unit]
Description=%s（Linux 版）
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/env python3 "%s" run
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
""" % (APP_NAME, script)


def cmd_install(_args):
    BIN_FILE.parent.mkdir(parents=True, exist_ok=True)
    script_src = Path(os.path.abspath(__file__))
    if script_src.resolve() != BIN_FILE.resolve():
        shutil.copyfile(script_src, BIN_FILE)
    try:
        os.chmod(BIN_FILE, 0o755)
    except Exception:
        pass
    SYSTEMD_DIR.mkdir(parents=True, exist_ok=True)
    UNIT_FILE.write_text(_unit_text(), encoding="utf-8")
    print("已安装命令：%s" % BIN_FILE)
    print("已写入服务：%s" % UNIT_FILE)
    path_env = os.environ.get("PATH", "")
    if str(BIN_FILE.parent) not in path_env.split(":"):
        print("提示：%s 可能不在 PATH 中，可把下面一行加入 ~/.bashrc：" % BIN_FILE.parent)
        print('  export PATH="$HOME/.local/bin:$PATH"')
    if not shutil.which("systemctl"):
        print("未找到 systemctl，无法注册为 systemd 服务。可直接运行：")
        print("  %s run" % BIN_FILE)
        return 0
    rc, out = run_cmd(["systemctl", "--user", "show-environment"], timeout=5.0)
    if rc != 0:
        print("无法连接 systemd 用户会话（%s）。" % out[:160])
        print("可手动运行：%s run   （或先登录桌面会话后再执行 install）" % BIN_FILE)
        return 1
    run_cmd(["systemctl", "--user", "daemon-reload"], timeout=8.0)
    rc, out = run_cmd(["systemctl", "--user", "enable", "--now", UNIT_NAME], timeout=12.0)
    if rc != 0:
        print("启用服务失败：%s" % out)
        return 1
    # Always restart so an updated script file is loaded immediately.
    run_cmd(["systemctl", "--user", "restart", UNIT_NAME], timeout=8.0)
    print("已启用并启动 systemd 用户服务：%s" % UNIT_NAME)
    print("现在可以运行：cqjtu-net-watchdog status   或   cqjtu-net-watchdog watch")
    if not config_configured(load_config()):
        print("⚠ 尚未配置账号：请运行 cqjtu-net-watchdog setup")
    return 0


def cmd_uninstall(args):
    purge = bool(getattr(args, "purge", False))
    if shutil.which("systemctl"):
        run_cmd(["systemctl", "--user", "disable", "--now", UNIT_NAME], timeout=8.0)
    try:
        if UNIT_FILE.exists():
            UNIT_FILE.unlink()
    except Exception:
        pass
    if shutil.which("systemctl"):
        run_cmd(["systemctl", "--user", "daemon-reload"], timeout=8.0)
    try:
        if BIN_FILE.exists():
            BIN_FILE.unlink()
    except Exception:
        pass
    if purge:
        try:
            if CONFIG_FILE.exists():
                CONFIG_FILE.unlink()
        except Exception:
            pass
    print("已卸载 systemd 服务与命令。" + ("已删除配置。" if purge else "配置已保留。"))
    return 0


def _systemctl_action(action):
    if not shutil.which("systemctl"):
        print("未找到 systemctl，请直接运行：%s run" % BIN_FILE)
        return 1
    if action == "restart":
        run_cmd(["systemctl", "--user", "daemon-reload"], timeout=6.0)
    rc, out = run_cmd(["systemctl", "--user", action, UNIT_NAME], timeout=10.0)
    if rc != 0:
        print("systemctl --user %s 失败：%s" % (action, out[:200]))
        if action == "start":
            print("若尚未安装服务，请先运行 cqjtu-net-watchdog install。")
        return 1
    print("已执行：systemctl --user %s %s" % (action, UNIT_NAME))
    return 0


def cmd_logs(args):
    log_file = DISCONNECT_LOG_FILE if getattr(args, "disconnect", False) else LOG_FILE
    if not log_file.exists():
        print("暂无日志：%s" % log_file)
        return 0
    lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    tail = lines[-int(args.lines):]
    for line in tail:
        print(line)
    if args.follow:
        try:
            with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                f.seek(0, os.SEEK_END)
                while True:
                    line = f.readline()
                    if line:
                        print(line.rstrip("\n"), flush=True)
                    else:
                        time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    return 0


def cmd_about(_args):
    print("%s · %s %s" % (APP_NAME, EDITION, VERSION))
    print("项目地址：%s" % PROJECT_URL)
    print("配置文件：%s" % CONFIG_FILE)
    print("状态目录：%s" % STATE_DIR)
    print("断线日志：%s" % DISCONNECT_LOG_FILE)
    return 0


def cmd_once(_args):
    cfg = load_config()
    if not config_configured(cfg):
        print("尚未配置账号，请先运行：cqjtu-net-watchdog setup")
        return 1
    if check_online(timeout=5.0):
        print("在线：网络连接正常。")
        return 0
    print("检测到离线，开始检查门户状态并按需注销/登录 ...")
    ok = recover_once(cfg, "once")
    print("结果：%s" % ("已恢复，网络连接正常。" if ok else "恢复失败，请查看日志或稍后重试。"))
    return 0 if ok else 1


def cmd_reconnect(_args):
    cfg = load_config()
    if not config_configured(cfg):
        print("尚未配置账号，请先运行：cqjtu-net-watchdog setup")
        return 1
    print("手动重连：检查门户状态 -> 必要时注销 -> 动态 AC 登录 -> 验证网络 ...")
    ok = recover_once(cfg, "manual")
    print("结果：%s" % ("已恢复，网络连接正常。" if ok else "恢复失败；请查看 cqjtu-net-watchdog logs。"))
    return 0 if ok else 1


def cmd_logout(_args):
    cfg = load_config()
    ctx = resolve_network(cfg)
    portal_ctx = probe_portal_context()
    ip = ctx.get("ip") or portal_ctx.get("user_ip") or ""
    if not ip:
        print("找不到可用的本机 IP 或门户 wlanuserip。")
        return 1
    mark_manual_disconnect("cli-logout")
    ok = portal_logout(ip, portal_ctx.get("ac_ip") or "", portal_ctx.get("ac_name") or "")
    print("注销%s（ip=%s）" % ("成功" if ok else "未确认成功", ip))
    return 0 if ok else 1


def cmd_login(_args):
    cfg = load_config()
    if not config_configured(cfg):
        print("尚未配置账号，请先运行：cqjtu-net-watchdog setup")
        return 1
    ctx = prepare_network(cfg)
    portal_ctx = probe_portal_context()
    ip = ctx.get("ip") or portal_ctx.get("user_ip") or ""
    if not ip:
        print("找不到可用的本机 IP 或门户 wlanuserip。")
        return 1
    wireless = ctx.get("link") == "wifi"
    candidates = build_ac_candidates(cfg, portal_ctx, wireless)
    for ac_ip, ac_name, source in candidates:
        print("尝试 AC 候选：%s（ip=%s，ac_ip=%s）" % (
            source, ip, ac_ip or "(空)"))
        portal_login(cfg, ip, ac_ip, ac_name)
        if verify_online_after_login(POST_LOGIN_VERIFY_TIMEOUT):
            print("登录成功：网络连接正常。")
            return 0
    print("所有 AC 候选均未通过网络验证。")
    return 1


def build_parser():
    p = argparse.ArgumentParser(
        prog="cqjtu-net-watchdog",
        description="%s · %s（无图形界面，状态清晰可见）" % (APP_NAME, EDITION),
    )
    p.add_argument("--version", action="version", version="%s %s %s" % (APP_NAME, EDITION, VERSION))
    sub = p.add_subparsers(dest="command")

    sub.add_parser("status", help="查看运行与网络状态（默认命令）")
    sub.add_parser("watch", help="终端实时状态面板")
    sub.add_parser("setup", help="交互设置账号、密码、运营商、网络模式")
    sub.add_parser("install", help="安装为 systemd 用户服务并启动")
    un = sub.add_parser("uninstall", help="卸载服务和命令")
    un.add_argument("--purge", action="store_true", help="同时删除本地账号配置")
    for act in ("start", "stop", "restart"):
        sub.add_parser(act, help="systemctl --user %s" % act)
    lg = sub.add_parser("logs", help="查看日志")
    lg.add_argument("-n", "--lines", type=int, default=60, help="显示最近 N 行，默认 60")
    lg.add_argument("-f", "--follow", action="store_true", help="持续跟踪日志")
    lg.add_argument("--disconnect", action="store_true", help="查看运营商主动断线日志")
    sub.add_parser("about", help="查看项目地址与文件位置")
    sub.add_parser("run", help="前台运行看门狗（systemd 使用）")
    sub.add_parser("once", help="检测一次，离线则自动恢复")
    sub.add_parser("reconnect", help="立即执行一次条件注销 -> 动态 AC 登录 -> 验证网络")
    sub.add_parser("logout", help="仅执行门户注销")
    sub.add_parser("login", help="仅执行门户登录并验证网络")
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.command or "status"
    if cmd == "status":
        return cmd_status(args)
    if cmd == "watch":
        return cmd_watch(args)
    if cmd == "setup":
        return cmd_setup(args)
    if cmd == "install":
        return cmd_install(args)
    if cmd == "uninstall":
        return cmd_uninstall(args)
    if cmd in ("start", "stop", "restart"):
        return _systemctl_action(cmd)
    if cmd == "logs":
        return cmd_logs(args)
    if cmd == "about":
        return cmd_about(args)
    if cmd == "run":
        return run_daemon()
    if cmd == "once":
        return cmd_once(args)
    if cmd == "reconnect":
        return cmd_reconnect(args)
    if cmd == "logout":
        return cmd_logout(args)
    if cmd == "login":
        return cmd_login(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())