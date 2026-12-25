# -*- coding: utf-8 -*-
"""Pure-HTTP campus network watchdog for CQJTU Dr.COM portal.

No browser, no Edge, no mouse simulation: only HTTP requests.
Flow when baidu.com is unreachable:
  1. make sure WLAN is associated to cqjtu-wlan
  2. create a short-lived recovery gate so the rough browser-click tray
     watchdog stands by while this script tries first
  3. HTTP logout:  GET http://172.19.7.17:801/eportal/portal/logout
                   (same request as the portal logout button)
  4. HTTP login:   GET http://172.19.7.17:801/eportal/portal/login with
                   the params from the working manual login page (account +
                   selected ISP suffix + password + WLAN AC IP/name)
  5. verify https://www.baidu.com is really reachable
If the script fails, the gate expires and the rough tray EXE takes over.

Modes:
  python script_watchdog.py             # daemon loop (default interval 3s)
  python script_watchdog.py --once      # single check/recovery attempt
  python script_watchdog.py --logout    # script logout only (for testing)
  python script_watchdog.py --login     # script login only + verify baidu
  python script_watchdog.py --status    # check online once
"""
import argparse
import ctypes
import datetime
import http.cookiejar
import json
import os
import random
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import config_store

PORTAL_HOST = "172.19.7.17"
PORTAL_URL = "http://172.19.7.17/"
LOGIN_ENDPOINT = "http://172.19.7.17:801/eportal/portal/login"
LOGOUT_ENDPOINT = "http://172.19.7.17:801/eportal/portal/logout"
BAIDU_URL = "https://www.baidu.com/"

WLAN_AC_IP = os.environ.get("CAMPUS_WLAN_AC_IP", "172.30.20.254")
WLAN_AC_NAME = os.environ.get("CAMPUS_WLAN_AC_NAME", "Ruijie_Ac_e7b008")
WLAN_INTERFACE = "WLAN"
WLAN_SSID = "cqjtu-wlan"
WLAN_PROFILE = "cqjtu-wlan"
WLAN_CONNECT_TIMEOUT = 25

DEFAULT_INTERVAL = float(os.environ.get("CAMPUS_SCRIPT_INTERVAL", "3"))
LOGIN_WAIT = float(os.environ.get("CAMPUS_SCRIPT_LOGIN_WAIT", "25"))
RETRY_GAP = float(os.environ.get("CAMPUS_SCRIPT_RETRY_GAP", "45"))
GATE_TTL = 35.0
# Keep in sync with the click-fallback EXE folder when deployed together.
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    RESOURCE_DIR = getattr(sys, "_MEIPASS", BASE_DIR)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    RESOURCE_DIR = BASE_DIR
LOG_FILE = os.environ.get("CAMPUS_SCRIPT_LOG", os.path.join(BASE_DIR, "script_watchdog.log"))
GATE_FILE = os.environ.get("CAMPUS_SCRIPT_GATE", os.path.join(BASE_DIR, "script_recovery.gate"))
LOCK_NAME = "CampusNetHttp_CQJTU_v1"
_mutex_handle = None
_RECOVERY_LOCK = threading.Lock()
_STATUS = {"state": "starting", "wlan_ok": None, "ip": ""}


def set_status(state, wlan_ok=None, ip=None):
    global _STATUS
    _STATUS = {
        "state": state,
        "wlan_ok": wlan_ok if wlan_ok is not None else _STATUS.get("wlan_ok"),
        "ip": ip if ip is not None else _STATUS.get("ip", ""),
    }


def get_status():
    st = _STATUS
    state = st.get("state")
    if state == "online":
        return "ONLINE (ip=%s)" % (st.get("ip") or "?")
    if state == "recovering":
        return "RECOVERING..."
    if state == "offline":
        return "OFFLINE (wlan_ok=%s)" % st.get("wlan_ok")
    if state == "unconfigured":
        return "CONFIG NEEDED (未配置账号)"
    return str(state or "starting").upper()


def acquire_single_instance():
    """Windows named mutex so double-clicking twice never starts two daemons."""
    global _mutex_handle
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        handle = kernel32.CreateMutexW(None, False, LOCK_NAME)
        last_err = kernel32.GetLastError()
        if not handle:
            return True
        if last_err == 183:  # ERROR_ALREADY_EXISTS
            try:
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle.restype = ctypes.c_bool
                kernel32.CloseHandle(handle)
            except Exception:
                pass
            return None
        _mutex_handle = handle
        return handle
    except Exception:
        return True

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0"
)
LOGIN_UA = BROWSER_UA + "|sw:1536|sh:864|dpr:1.0000000149011612"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_cookie_jar = http.cookiejar.CookieJar()


# ------------------------- logging -------------------------
def _ascii(text):
    return str(text).encode("ascii", "backslashreplace").decode("ascii")


class Logger:
    def __init__(self, path):
        self.path = path
        self._rotate()

    def _rotate(self):
        try:
            if os.path.exists(self.path) and os.path.getsize(self.path) > 5 * 1024 * 1024:
                old = self.path + ".old"
                if os.path.exists(old):
                    os.remove(old)
                os.replace(self.path, old)
        except Exception:
            pass

    def log(self, level, msg):
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = "%s [%s] %s" % (ts, level, _ascii(msg))
        try:
            if sys.stdout is not None:
                print(line, flush=True)
        except Exception:
            pass
        try:
            with open(self.path, "a", encoding="utf-8", errors="replace") as f:
                f.write(line + "\n")
        except Exception:
            pass


LOG = Logger(LOG_FILE)


def info(msg):
    LOG.log("INFO", msg)


def warn(msg):
    LOG.log("WARN", msg)


def error(msg):
    LOG.log("ERROR", msg)


# ------------------------- HTTP helpers -------------------------
def _opener(ssl_unverified=False):
    handlers = [urllib.request.ProxyHandler({})]
    if ssl_unverified:
        handlers.append(urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
    return urllib.request.build_opener(*handlers, urllib.request.HTTPCookieProcessor(_cookie_jar))


def http_get(url, timeout=8.0, referer=None):
    headers = {
        "User-Agent": BROWSER_UA,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    try:
        with _opener().open(req, timeout=timeout) as resp:
            body = resp.read(16384).decode("utf-8", "replace")
            return resp.status, body
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(4096).decode("utf-8", "replace")
        except Exception:
            body = ""
        return exc.code, body
    except Exception as exc:
        return 0, repr(exc)


def check_online(timeout=5.0):
    """Only real baidu.com reachability counts as ONLINE."""
    req = urllib.request.Request(
        BAIDU_URL,
        headers={"User-Agent": BROWSER_UA, "Accept": "*/*"},
    )
    try:
        with _opener(ssl_unverified=True).open(req, timeout=timeout) as resp:
            body = resp.read(4096).decode("utf-8", "ignore").lower()
            return resp.status == 200 and "baidu" in body
    except Exception:
        return False


def _parse_ipv4(ip):
    try:
        parts = [int(x) for x in str(ip).strip().split(".")]
    except Exception:
        return None
    if len(parts) != 4 or any(p < 0 or p > 255 for p in parts):
        return None
    return tuple(parts)


def _is_usable_lan_ip(ip):
    """Reject loopback, APIPA, and Clash/TUN fake-IP ranges (198.18.0.0/15)."""
    p = _parse_ipv4(ip)
    if p is None:
        return False
    if p[0] in (0, 127):
        return False
    if p[0] == 169 and p[1] == 254:
        return False
    if p[0] == 198 and p[1] in (18, 19):
        return False
    return True


def _win_adapter_ipv4s():
    """Return [(description, if_type, ip, gateway)] for physical-ish adapters."""
    import ctypes.wintypes as wt

    class IP_ADDR_STRING(ctypes.Structure):
        pass

    IP_ADDR_STRING._fields_ = [
        ("Next", ctypes.POINTER(IP_ADDR_STRING)),
        ("IpAddress", ctypes.c_char * 16),
        ("IpMask", ctypes.c_char * 16),
        ("Context", wt.DWORD),
    ]

    class IP_ADAPTER_INFO(ctypes.Structure):
        pass

    IP_ADAPTER_INFO._fields_ = [
        ("Next", ctypes.POINTER(IP_ADAPTER_INFO)),
        ("ComboIndex", wt.DWORD),
        ("AdapterName", ctypes.c_char * 260),
        ("Description", ctypes.c_char * 132),
        ("AddressLength", wt.UINT),
        ("Address", ctypes.c_ubyte * 8),
        ("Index", wt.DWORD),
        ("Type", wt.UINT),
        ("DhcpEnabled", wt.UINT),
        ("CurrentIpAddress", ctypes.POINTER(IP_ADDR_STRING)),
        ("IpAddressList", IP_ADDR_STRING),
        ("GatewayList", IP_ADDR_STRING),
        ("DhcpServer", IP_ADDR_STRING),
        ("HaveWins", wt.BOOL),
        ("PrimaryWinsServer", IP_ADDR_STRING),
        ("SecondaryWinsServer", IP_ADDR_STRING),
        ("LeaseObtained", ctypes.c_longlong),
        ("LeaseExpires", ctypes.c_longlong),
    ]

    func = ctypes.windll.iphlpapi.GetAdaptersInfo
    func.restype = wt.DWORD
    func.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.ULONG)]
    size = wt.ULONG(0)
    rc = func(None, ctypes.byref(size))
    if rc not in (0, 111) or size.value <= 0:
        return []
    buf = ctypes.create_string_buffer(size.value + 1024)
    sz = wt.ULONG(len(buf))
    rc = func(ctypes.cast(buf, ctypes.c_void_p), ctypes.byref(sz))
    if rc != 0:
        return []
    entries = []
    cur = ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_INFO))
    while cur:
        a = cur.contents
        desc = a.Description.decode("mbcs", "replace")
        ip = a.IpAddressList.IpAddress.decode("ascii", "ignore").strip()
        gw = a.GatewayList.IpAddress.decode("ascii", "ignore").strip()
        entries.append((desc, int(a.Type), ip, gw))
        cur = a.Next
    return entries


def get_local_ip():
    """Get the real WLAN/Ethernet IPv4, never Clash/Meta/Tailscale TUN IP.

    The old UDP-connect trick returns 198.18.0.1 whenever Clash TUN is on,
    which makes the portal reject login with "not this terminal". Prefer the
    real adapter that has a gateway and is not a virtual/tunnel/VPN adapter.
    """
    if os.name == "nt":
        virtual_words = (
            "tun", "wintun", "wireguard", "tailscale", "clash", "mihomo",
            "vpn", "virtual", "hyper-v", "vethernet", "vmware", "virtualbox",
            "loopback", "teredo", "isatap", "bluetooth", "wi-fi direct",
            "wifi direct", "sangfor", "npcap", "openvpn", "zerotier",
            "hamachi", "anyconnect", "fortinet", "proton",
        )
        best = None
        for desc, if_type, ip, gw in _win_adapter_ipv4s():
            if not _is_usable_lan_ip(ip):
                continue
            gw_ok = _is_usable_lan_ip(gw)
            if gw and gw != "0.0.0.0" and not gw_ok:
                continue
            dlower = desc.lower()
            if any(word in dlower for word in virtual_words):
                continue
            score = 0
            if if_type == 71:  # IEEE 802.11 wireless
                score += 120
            elif if_type == 6:  # Ethernet
                score += 40
            if any(k in dlower for k in ("wi-fi", "wifi", "wireless", "wlan", "802.11")):
                score += 60
            if gw_ok:
                score += 80
            p = _parse_ipv4(ip)
            if p and (p[0] == 10 or (p[0] == 172 and 16 <= p[1] <= 31) or (p[0] == 192 and p[1] == 168)):
                score += 20
            if best is None or score > best[0]:
                best = (score, ip)
        if best is not None and best[0] >= 0:
            return best[1]

    # Fallback 1: hostname resolution, filtering TUN/APIPA addresses.
    try:
        _, _, ips = socket.gethostbyname_ex(socket.gethostname())
        good = [ip for ip in ips if _is_usable_lan_ip(ip)]

        def rank_ip(ip):
            p = _parse_ipv4(ip)
            if p and p[0] == 10:
                return 0
            if p and p[0] == 192 and p[1] == 168:
                return 1
            if p and p[0] == 172 and 16 <= p[1] <= 31:
                return 2
            return 3

        if good:
            good.sort(key=rank_ip)
            return good[0]
    except Exception:
        pass

    # Fallback 2: UDP route lookup, still rejecting TUN fake-IP ranges.
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((PORTAL_HOST, 80))
            ip = s.getsockname()[0]
            if _is_usable_lan_ip(ip):
                return ip
        finally:
            s.close()
    except Exception:
        pass
    return ""


def manual_page_url(ip):
    return (
        "http://%s/a79.htm?wlanuserip=%s&wlanacip=%s&wlanacname=%s"
        % (PORTAL_HOST, ip or "0.0.0.0", WLAN_AC_IP, WLAN_AC_NAME)
    )


def redact_url(url):
    s = re.sub(r"(user_password|password|upass)=([^&]*)", r"\1=***", str(url), flags=re.I)
    s = re.sub(r"(user_account)=([^&]*)", r"\1=***", s, flags=re.I)
    return s


def parse_jsonp(text):
    s = (text or "").strip()
    try:
        start = s.find("{")
        end = s.rfind("}")
        if start >= 0 and end > start:
            return json.loads(s[start : end + 1])
    except Exception:
        pass
    return {}


def response_summary(text):
    obj = parse_jsonp(text)
    if obj:
        result = obj.get("result")
        msg = _ascii(obj.get("msg", ""))[:160]
        return "result=%s msg=%s" % (result, msg)
    return "body=%s" % _ascii((text or "")[:160].replace("\n", " "))


# ------------------------- gate coordination -------------------------
def touch_gate():
    """Tell the rough tray watchdog: script recovery is in progress."""
    try:
        with open(GATE_FILE, "w", encoding="ascii") as f:
            f.write("%.3f\n" % time.time())
        return True
    except Exception as exc:
        warn("failed to write recovery gate %s: %r" % (GATE_FILE, exc))
        return False


def clear_gate():
    try:
        os.remove(GATE_FILE)
    except FileNotFoundError:
        pass
    except Exception as exc:
        warn("failed to remove recovery gate: %r" % (exc,))


# ------------------------- WLAN helpers -------------------------
def _decode(data):
    for enc in ("mbcs", "utf-8", "gbk"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode("utf-8", "replace")


def _run(cmd, timeout=10):
    try:
        p = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            creationflags=NO_WINDOW,
        )
        return p.returncode, _decode(p.stdout or b"")
    except Exception as exc:
        return -1, repr(exc)


def wlan_state():
    rc, out = _run(["netsh", "wlan", "show", "interfaces"], timeout=8)
    if rc != 0:
        return False, ""
    m = re.search(r"(?m)^\s*(?:State|\u72b6\u6001)\s*:\s*(.+?)\s*$", out)
    state = m.group(1).strip().lower() if m else ""
    m2 = re.search(r"(?m)^\s*SSID\s*:\s*(.+?)\s*$", out)
    ssid = m2.group(1).strip() if m2 else ""
    connected = state in ("connected", "\u5df2\u8fde\u63a5")
    return connected, ssid


def wlan_ready():
    connected, ssid = wlan_state()
    return bool(connected and ssid.lower() == WLAN_SSID.lower())


def ensure_wlan():
    connected, ssid = wlan_state()
    if connected and ssid.lower() == WLAN_SSID.lower() and get_local_ip():
        return True, "connected ssid=%s ip=%s" % (ssid, get_local_ip())
    if connected:
        info("wlan connected to wrong ssid=%r; disconnecting" % ssid)
        _run(["netsh", "wlan", "disconnect", "interface=%s" % WLAN_INTERFACE], timeout=8)
    info("wlan not ready (connected=%s ssid=%r); connecting profile '%s'" % (connected, ssid, WLAN_PROFILE))
    rc, out = _run(
        [
            "netsh",
            "wlan",
            "connect",
            "name=%s" % WLAN_PROFILE,
            "ssid=%s" % WLAN_SSID,
            "interface=%s" % WLAN_INTERFACE,
        ],
        timeout=15,
    )
    if rc != 0:
        warn("netsh wlan connect failed rc=%s: %s" % (rc, out.strip()[:200]))
    deadline = time.time() + WLAN_CONNECT_TIMEOUT
    while time.time() < deadline:
        time.sleep(1.0)
        connected, ssid = wlan_state()
        if connected and ssid.lower() == WLAN_SSID.lower():
            ip = get_local_ip()
            if ip:
                info("wlan connected: ssid=%s ip=%s" % (ssid, ip))
                return True, "connected ssid=%s ip=%s" % (ssid, ip)
    connected, ssid = wlan_state()
    return False, "timeout waiting for wlan (connected=%s ssid=%r)" % (connected, ssid)


# ------------------------- portal script operations -------------------------
def script_logout():
    """HTTP logout, same request the portal page sends on logout click.

    Captured from the live online portal page's logout.init() ->
    logout.logout_portal() -> util._jsonp() without actually clicking:
      URL http://172.19.7.17:801/eportal/portal/logout
      login_method=1, user_account=drcom, user_password=123, ac_logout=1,
      register_mode=1, wlan_vlan_id=1, wlan_user_mac=000000000000,
      empty wlan_ac_ip/name, jsVersion=4.2.2 + callback/v/lang
    """
    ip = get_local_ip()
    if not ip:
        warn("script logout failed: cannot determine local WLAN IP")
        return False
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
        ("wlan_ac_ip", ""),
        ("wlan_ac_name", ""),
        ("jsVersion", "4.2.2"),
        ("v", str(random.randint(500, 9999))),
        ("lang", "zh"),
    ]
    url = LOGOUT_ENDPOINT + "?" + urllib.parse.urlencode(params)
    info("script logout request: %s" % url)
    status, body = http_get(url, timeout=8.0, referer=PORTAL_URL)
    ok = status == 200 and parse_jsonp(body).get("result") == 1
    info("script logout response: http=%s %s" % (status, response_summary(body)))
    if not ok:
        warn("script logout notice: http=%s body=%s" % (status, _ascii(str(body)[:200])))
    return ok


def build_login_url(ip):
    settings = config_store.load_settings()
    account = settings["account"]
    password = settings["password"]
    if not account or not password:
        raise ValueError("account/password not configured")
    suffix = config_store.isp_suffix(settings.get("isp"))
    params = [
        ("callback", "dr1006"),
        ("login_method", "1"),
        ("user_account", ",0,%s%s" % (account, suffix)),
        ("user_password", password),
        ("wlan_user_ip", ip),
        ("wlan_user_ipv6", ""),
        ("wlan_user_mac", "000000000000"),
        ("wlan_vlan_id", "0"),
        ("wlan_ac_ip", WLAN_AC_IP),
        ("wlan_ac_name", WLAN_AC_NAME),
        ("mac_type", "0"),
        ("UA", LOGIN_UA),
        ("jsVersion", "4.2.2"),
        ("terminal_type", "1"),
        ("lang", "zh-cn"),
        ("v", str(random.randint(500, 9999))),
        ("lang", "zh"),
    ]
    return LOGIN_ENDPOINT + "?" + urllib.parse.urlencode(params, safe="")


def script_login():
    """HTTP login replicating the login page request that really works."""
    ip = get_local_ip()
    if not ip:
        warn("script login failed: cannot determine local WLAN IP")
        return False
    try:
        url = build_login_url(ip)
    except ValueError as exc:
        warn("script login skipped: %s" % exc)
        return False
    referer = manual_page_url(ip)
    info("script login request: %s" % redact_url(url))
    status, body = http_get(url, timeout=10.0, referer=referer)
    ok = status == 200
    info("script login response: http=%s %s" % (status, response_summary(body)))
    if not ok:
        warn("script login failed: http=%s body=%s" % (status, _ascii(str(body)[:200])))
    return ok


def recover_script():
    """One full recovery attempt: gate -> logout -> login -> verify baidu."""
    with _RECOVERY_LOCK:
        settings = config_store.load_settings()
        if not config_store.is_configured(settings):
            set_status("unconfigured")
            warn("script recovery skipped: account/password not configured")
            return False
        info("recovery start: script HTTP logout -> HTTP login (isp=%s)" % settings.get("isp"))
        set_status("recovering")
        touch_gate()
        wlan_ok, detail = wlan_ready(), ""
        if not wlan_ok:
            ok_w, detail = ensure_wlan()
            info("ensure_wlan -> ok=%s detail=%s" % (ok_w, detail))
        else:
            info("wlan ready: ip=%s" % get_local_ip())

        script_logout()
        time.sleep(0.4)
        touch_gate()
        script_login()

        start = time.time()
        while time.time() - start < LOGIN_WAIT:
            if check_online(timeout=2.5):
                elapsed = time.time() - start
                clear_gate()
                set_status("online", wlan_ok=wlan_ready(), ip=get_local_ip())
                info("script recovery SUCCESS: baidu reachable after %.1fs" % elapsed)
                return True
            time.sleep(0.8)
        warn(
            "script recovery FAILED: baidu still unreachable after %.0fs; "
            "leaving gate to expire for click fallback" % LOGIN_WAIT
        )
        set_status("offline", wlan_ok=wlan_ready(), ip=get_local_ip())
        return False


def manual_recovery():
    """Tray-menu recovery: same strategy as daemon, run on demand."""
    info("manual recovery requested")
    if not config_store.is_configured():
        set_status("unconfigured")
        warn("manual recovery skipped: account/password not configured")
        return False
    if check_online(timeout=5.0):
        clear_gate()
        set_status("online", wlan_ok=wlan_ready(), ip=get_local_ip())
        info("manual recovery skipped: already ONLINE")
        return True
    wlan_ok, detail = wlan_ready(), ""
    if not wlan_ok:
        wlan_ok, detail = ensure_wlan()
        info("ensure_wlan -> ok=%s detail=%s" % (wlan_ok, detail))
    if wlan_ok and check_online(timeout=4.0):
        clear_gate()
        set_status("online", wlan_ok=True, ip=get_local_ip())
        info("manual recovery SUCCESS after WLAN reconnect")
        return True
    if recover_script():
        info("manual recovery SUCCESS by script HTTP logout->login")
        return True
    error("manual recovery FAILED")
    return False


def status_line():
    wlan_ok = wlan_ready()
    online = check_online(timeout=5.0) if wlan_ok else False
    set_status("online" if online else "offline", wlan_ok=wlan_ok, ip=get_local_ip())
    info("status: wlan_ok=%s local_ip=%s online=%s" % (wlan_ok, get_local_ip(), online))
    return wlan_ok, online


# ------------------------- loops -------------------------
def _sleep(seconds, stop_event=None):
    if stop_event is not None:
        return stop_event.wait(seconds)
    time.sleep(seconds)
    return False


def run_once():
    if not config_store.is_configured():
        warn("account/password not configured; set them from the tray menu first")
        return 1
    wlan_ok, online = status_line()
    if online:
        return 0
    if not wlan_ok:
        ok_w, detail = ensure_wlan()
        info("ensure_wlan -> ok=%s detail=%s" % (ok_w, detail))
        if check_online(timeout=5.0):
            set_status("online", wlan_ok=wlan_ready(), ip=get_local_ip())
            info("network RECOVERED after WLAN reconnect")
            return 0
    if recover_script():
        info("network RECOVERED by script HTTP logout->login")
        return 0
    error("script single check failed")
    return 1


def run_daemon(interval, stop_event=None):
    info(
        "script watchdog started (interval=%.1fs, retry_gap=%.0fs, gate=%s, log=%s)"
        % (interval, RETRY_GAP, GATE_FILE, LOG_FILE)
    )
    set_status("starting", ip=get_local_ip())
    last_state = None
    last_try = 0.0
    last_heartbeat = 0.0
    while not (stop_event is not None and stop_event.is_set()):
        try:
            if not config_store.is_configured():
                if last_state != "unconfigured":
                    info("account/password not configured; waiting for settings")
                    set_status("unconfigured")
                    last_state = "unconfigured"
                    last_try = 0.0
                if _sleep(interval, stop_event):
                    break
                continue
            now = time.time()
            ok_wlan = wlan_ready()
            online = check_online(timeout=4.0) if ok_wlan else False
            set_status("online" if online else "offline", wlan_ok=ok_wlan, ip=get_local_ip())

            if online:
                if last_state is not True:
                    info("network ONLINE (wlan_ok=%s ip=%s)" % (ok_wlan, get_local_ip()))
                last_state = True
                last_try = 0.0
                if now - last_heartbeat >= 300:
                    info("heartbeat: ONLINE wlan_ok=%s" % ok_wlan)
                    last_heartbeat = now
                if _sleep(interval, stop_event):
                    break
                continue

            if last_state is not False:
                warn("network OFFLINE detected (wlan_ok=%s)" % ok_wlan)
            last_state = False

            if not ok_wlan:
                ok2, detail = ensure_wlan()
                info("ensure_wlan -> ok=%s detail=%s" % (ok2, detail))
                if ok2 and check_online(timeout=4.0):
                    info("network RECOVERED after WLAN reconnect")
                    set_status("online", wlan_ok=True, ip=get_local_ip())
                    last_state = True
                    last_try = 0.0
                    continue

            if last_try == 0.0 or (now - last_try) >= RETRY_GAP:
                last_try = now
                if recover_script():
                    info("network RECOVERED by script HTTP logout->login")
                    last_state = True
                    last_try = 0.0
                    continue
                warn("script recovery did not restore internet; next script retry in %.0fs" % RETRY_GAP)
            if _sleep(2.0, stop_event):
                break

        except KeyboardInterrupt:
            info("script watchdog stopped (KeyboardInterrupt)")
            return 0
        except Exception as exc:
            error("unexpected error: %r" % (exc,))
            if _sleep(3.0, stop_event):
                break
    info("script watchdog stopped")
    return 0


def main():
    ap = argparse.ArgumentParser(description="CQJTU Dr.COM script-based network watchdog")
    ap.add_argument("--once", action="store_true", help="single check/recovery then exit")
    ap.add_argument("--status", action="store_true", help="print status and exit")
    ap.add_argument("--logout", action="store_true", help="run script HTTP logout only")
    ap.add_argument("--login", action="store_true", help="run script HTTP login only and verify baidu")
    ap.add_argument("--interval", type=float, default=DEFAULT_INTERVAL, help="online check interval seconds")
    args = ap.parse_args()
    if args.status:
        _, online = status_line()
        return 0 if online else 1
    if args.logout:
        touch_gate()
        info("manual test: script logout requested")
        return 0 if script_logout() else 1
    if args.login:
        touch_gate()
        info("manual test: script login requested")
        ok_login = script_login()
        start = time.time()
        while time.time() - start < LOGIN_WAIT:
            if check_online(timeout=2.5):
                clear_gate()
                info("manual script login SUCCESS: baidu reachable after %.1fs" % (time.time() - start))
                return 0
            time.sleep(0.8)
        warn("manual script login failed: baidu unreachable")
        return 1
    if args.once:
        return run_once()
    return run_daemon(max(1.0, args.interval))


if __name__ == "__main__":
    sys.exit(main())