# -*- coding: utf-8 -*-
"""Pure-HTTP campus network watchdog for CQJTU Dr.COM portal.

No browser, no Edge, no mouse simulation: only HTTP requests.
Flow when the network is unreachable:
  1. resolve network according to network_mode (auto=wired first / wired / wifi);
     never force Wi-Fi when wired Ethernet is usable, and never call
     netsh wlan connect while Software/Hardware radio is Off
  2. query /drcom/chkstatus for real portal state (IP, account, flow, time)
  3. probe the portal jump without following redirects and extract
     wlanacip / wlanacname / wlanuserip dynamically
  4. only logout first when the portal claims online but the network is
     unreachable (fake/stale session), or when login reports a session conflict
  5. try AC candidates in order: manual override -> dynamically extracted ->
     ("", "") for wired direct -> legacy Wi-Fi AC only if confirmed wireless
  6. verify the session with the lightweight generate_204 probe (204 means
     authorized internet access); Baidu HTTPS is only a rare fallback when
     the 204 endpoint itself fails for non-portal reasons.
If the script fails, the gate expires and the rough tray EXE takes over.

Modes:
  python script_watchdog.py             # daemon loop (default interval 3s)
  python script_watchdog.py --once      # single check/recovery attempt
  python script_watchdog.py --logout    # script logout only (for testing)
  python script_watchdog.py --login     # script login flow + verification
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
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import config_store
import network_utils as net

PORTAL_HOST = net.PORTAL_HOST
PORTAL_URL = net.PORTAL_URL
LOGIN_ENDPOINT = "http://172.19.7.17:801/eportal/portal/login"
LOGOUT_ENDPOINT = "http://172.19.7.17:801/eportal/portal/logout"

DEFAULT_INTERVAL = float(os.environ.get("CAMPUS_SCRIPT_INTERVAL", "3"))
LOGIN_WAIT = float(os.environ.get("CAMPUS_SCRIPT_LOGIN_WAIT", "25"))
CANDIDATE_VERIFY_WAIT = float(os.environ.get("CAMPUS_CANDIDATE_VERIFY_WAIT", "4.5"))
RETRY_GAP = float(os.environ.get("CAMPUS_SCRIPT_RETRY_GAP", "45"))
GATE_TTL = 35.0
# Keep in sync with the click-fallback EXE folder when deployed together.
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    RESOURCE_DIR = getattr(sys, "_MEIPASS", BASE_DIR)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    RESOURCE_DIR = BASE_DIR
LOG_FILE = os.environ.get("CAMPUS_SCRIPT_LOG", config_store.SCRIPT_LOG_PATH)
GATE_FILE = os.environ.get("CAMPUS_SCRIPT_GATE", config_store.GATE_PATH)
LOCK_NAME = "CampusNetHttp_CQJTU_v1"
_mutex_handle = None
_RECOVERY_LOCK = threading.Lock()
_STATUS = {"state": "starting", "wlan_ok": None, "ip": "", "link": "none", "mode": "auto"}


def set_status(state, wlan_ok=None, ip=None, link=None, mode=None):
    global _STATUS
    _STATUS = {
        "state": state,
        "wlan_ok": wlan_ok if wlan_ok is not None else _STATUS.get("wlan_ok"),
        "ip": ip if ip is not None else _STATUS.get("ip", ""),
        "link": link if link is not None else _STATUS.get("link", "none"),
        "mode": mode if mode is not None else _STATUS.get("mode", "auto"),
    }


def get_status():
    st = _STATUS
    state = st.get("state")
    if state == "online":
        return "ONLINE (ip=%s link=%s mode=%s)" % (
            st.get("ip") or "?",
            st.get("link") or "?",
            st.get("mode") or "?",
        )
    if state == "recovering":
        return "RECOVERING..."
    if state == "offline":
        return "OFFLINE (link=%s ip=%s mode=%s)" % (
            st.get("link") or "none",
            st.get("ip") or "?",
            st.get("mode") or "?",
        )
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
        try:
            folder = os.path.dirname(os.path.abspath(self.path))
            if folder:
                os.makedirs(folder, exist_ok=True)
        except Exception:
            pass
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
_OPENER_CACHE = {}
_OPENER_LOCK = threading.Lock()


def _opener(ssl_unverified=False):
    builder = urllib.request.build_opener
    key = (builder, bool(ssl_unverified), _cookie_jar)
    with _OPENER_LOCK:
        opener = _OPENER_CACHE.get(key)
        if opener is not None:
            return opener
        handlers = [urllib.request.ProxyHandler({})]
        if ssl_unverified:
            handlers.append(urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
        opener = builder(*handlers, urllib.request.HTTPCookieProcessor(_cookie_jar))
        if len(_OPENER_CACHE) > 8:
            _OPENER_CACHE.clear()
        _OPENER_CACHE[key] = opener
        return opener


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
        finally:
            try:
                exc.close()
            except Exception:
                pass
        return exc.code, body
    except Exception as exc:
        return 0, repr(exc)


def check_online(timeout=5.0):
    """Resilient online check.

    Primary: generate_204 (tiny HTTP request, zero-byte 204 response).
    A single failed probe is retried after 0.6s, so a transient packet loss
    never triggers a reconnect.  Baidu HTTPS is only a fallback when two 204
    probes failed for non-portal reasons.
    """
    probe_timeout = min(net.LIGHT_PROBE_TIMEOUT, max(0.8, float(timeout)))
    return net.check_online_resilient(timeout=probe_timeout)


def verify_online_after_login(timeout_seconds=net.POST_LOGIN_VERIFY_TIMEOUT):
    """Post-login verification: poll 204 probe; Baidu only as rare fallback."""
    return net.verify_online_after_login(
        timeout_seconds=timeout_seconds,
        sleep_fn=time.sleep,
    )


def get_network_context(settings=None):
    """Resolve physical adapters using config_store network_mode (wired first in auto)."""
    if settings is None:
        settings = config_store.load_settings()
    return net.resolve_network(settings)


def get_local_ip(settings=None):
    """Get the selected physical adapter IPv4.

    auto: wired Ethernet first, Wi-Fi only when no usable wired IP;
    wired: if_type=6 only; wifi: if_type=71 only.
    Never falls back to TUN/Clash fake-IP (198.18.0.0/15) or hostname/VPN IPs.
    """
    if os.name != "nt":
        return ""
    return get_network_context(settings).get("ip") or ""


def manual_page_url(ip, ac_ip="", ac_name=""):
    return (
        "http://%s/a79.htm?wlanuserip=%s&wlanacip=%s&wlanacname=%s"
        % (
            PORTAL_HOST,
            urllib.parse.quote(str(ip or "0.0.0.0"), safe=""),
            urllib.parse.quote(str(ac_ip or ""), safe=""),
            urllib.parse.quote(str(ac_name or ""), safe=""),
        )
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
        folder = os.path.dirname(os.path.abspath(GATE_FILE))
        if folder:
            os.makedirs(folder, exist_ok=True)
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
def wlan_state(settings=None):
    """Return (connected_to_target, current_ssid, wlan_status_dict)."""
    if settings is None:
        settings = config_store.load_settings()
    ssid = config_store.normalize_ssid(settings.get("ssid"))
    st = net.query_wlan_interfaces()
    iface = net.select_wlan_interface(st.get("interfaces") or [], ssid)
    if not iface:
        return False, "", st
    connected = bool(
        iface.get("connected") and iface.get("ssid", "").lower() == ssid.lower()
    )
    return connected, iface.get("ssid", ""), st


def wlan_ready(settings=None):
    connected, _ssid, _st = wlan_state(settings)
    return connected


def ensure_wlan(settings=None):
    """Backward-compatible wrapper around network_utils.ensure_wlan_connected."""
    if settings is None:
        settings = config_store.load_settings()
    return net.ensure_wlan_connected(settings, logger_info=info, logger_warn=warn)


def prepare_network(settings=None):
    if settings is None:
        settings = config_store.load_settings()
    return net.prepare_network(settings, logger_info=info, logger_warn=warn)


# ------------------------- portal script operations -------------------------
def script_logout(ip=None):
    """HTTP logout, same request the portal page sends on logout click.

    Captured from the live online portal page's logout.init() ->
    logout.logout_portal() -> util._jsonp() without actually clicking:
      URL http://172.19.7.17:801/eportal/portal/logout
      login_method=1, user_account=drcom, user_password=123, ac_logout=1,
      register_mode=1, wlan_vlan_id=1, wlan_user_mac=000000000000,
      empty wlan_ac_ip/name, jsVersion=4.2.2 + callback/v/lang
    """
    ip = ip or get_local_ip()
    if not ip:
        warn("script logout failed: cannot determine local physical adapter IP")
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
    obj = net.parse_jsonp(body)
    ok = status == 200 and str(obj.get("result")) == "1"
    info("script logout response: http=%s %s" % (status, response_summary(body)))
    if not ok:
        warn("script logout notice: http=%s body=%s" % (status, _ascii(str(body)[:200])))
    return ok


def build_login_url(ip, ac_ip="", ac_name="", settings=None):
    """Build the portal login URL with caller-provided AC values (no hardcoded AC)."""
    if settings is None:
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
        ("wlan_ac_ip", str(ac_ip or "")),
        ("wlan_ac_name", str(ac_name or "")),
        ("mac_type", "0"),
        ("UA", LOGIN_UA),
        ("jsVersion", "4.2.2"),
        ("terminal_type", "1"),
        ("lang", "zh-cn"),
        ("v", str(random.randint(500, 9999))),
        ("lang", "zh"),
    ]
    return LOGIN_ENDPOINT + "?" + urllib.parse.urlencode(params, safe="")


_CONFLICT_PATTERNS = (
    r"已经在线", r"已在线", r"已登录", r"已经登录", r"会话冲突",
    r"账号冲突", r"被占用", r"重复登录", r"already\s*(?:online|logged\s*in)",
    r"session\s*conflict", r"account\s*.*online",
)


def _is_session_conflict(msg):
    text = str(msg or "").lower()
    return any(re.search(pat, text, re.I) for pat in _CONFLICT_PATTERNS)


def login_once(ip, ac_ip="", ac_name="", settings=None, source=""):
    """Single HTTP login request for one AC candidate.

    result=1 alone is NOT treated as success; caller must verify connectivity.
    Returns dict: http_status, result, msg, conflict, ok_http.
    """
    try:
        url = build_login_url(ip, ac_ip, ac_name, settings)
    except ValueError as exc:
        warn("script login skipped: %s" % exc)
        return {"http_status": 0, "result": None, "msg": str(exc), "conflict": False, "ok_http": False}
    referer = manual_page_url(ip, ac_ip, ac_name)
    info(
        "script login request [%s]: ac_ip=%s ac_name=%s %s"
        % (source or "?", ac_ip or "(empty)", ac_name or "(empty)", redact_url(url))
    )
    status, body = http_get(url, timeout=8.0, referer=referer)
    obj = net.parse_jsonp(body)
    result = obj.get("result")
    msg = str(obj.get("msg", "") or "")
    conflict = _is_session_conflict(msg)
    info(
        "script login response [%s]: http=%s %s"
        % (source or "?", status, response_summary(body))
    )
    if conflict:
        warn("login reports session conflict [%s]: msg=%s" % (source or "?", _ascii(msg)[:160]))
    return {
        "http_status": status,
        "result": result,
        "msg": msg,
        "conflict": conflict,
        "ok_http": status == 200,
    }


def script_login(ip=None, ac_ip="", ac_name="", settings=None):
    """Backward-compatible single-attempt login (prefer attempt_login flow)."""
    if settings is None:
        settings = config_store.load_settings()
    ip = ip or get_local_ip(settings)
    if not ip:
        warn("script login failed: cannot determine local physical adapter IP")
        return False
    res = login_once(ip, ac_ip, ac_name, settings, source="direct")
    return bool(res.get("ok_http") and str(res.get("result")) == "1")


def _log_portal_status(portal):
    if portal.get("parsed"):
        info(
            "chkstatus: online=%s ip=%s account=%s used_flow=%s (%s) online_seconds=%s (%s)"
            % (
                portal.get("online"),
                portal.get("ip") or "-",
                net.mask_account(portal.get("account")) or "-",
                portal.get("used_flow") if portal.get("used_flow") is not None else "-",
                net.format_bytes(portal.get("used_flow"))
                if portal.get("used_flow") is not None
                else "-",
                portal.get("online_seconds")
                if portal.get("online_seconds") is not None
                else "-",
                net.format_duration(portal.get("online_seconds"))
                if portal.get("online_seconds") is not None
                else "-",
            )
        )
    else:
        warn(
            "chkstatus unavailable: http=%s error=%s"
            % (portal.get("http_status"), _ascii(portal.get("error") or "-")[:120])
        )


def _log_portal_context(ctx):
    info(
        "portal jump probe: http204=%s portal_http=%s ac_ip=%s ac_name=%s user_ip=%s source=%s"
        % (
            ctx.get("probe_status"),
            ctx.get("portal_status"),
            ctx.get("ac_ip") or "(none)",
            ctx.get("ac_name") or "(none)",
            ctx.get("user_ip") or "(none)",
            ctx.get("source") or "-",
        )
    )
    if ctx.get("probe_location"):
        info("portal jump Location: %s" % _ascii(str(ctx.get("probe_location"))[:240]))


def attempt_login(settings, network_ctx, portal_ctx=None, already_logged_out=False):
    """Try ordered AC candidates and verify connectivity after each. Never trusts result=1."""
    if portal_ctx is None:
        portal_ctx = net.probe_portal_context(timeout=3.0)
        _log_portal_context(portal_ctx)
    network_ctx = network_ctx or get_network_context(settings)
    ip = network_ctx.get("ip") or portal_ctx.get("user_ip") or ""
    if not ip:
        warn("login flow failed: no physical adapter IP and no wlanuserip extracted")
        return False
    if not network_ctx.get("ip") and portal_ctx.get("user_ip"):
        info("local adapter IP unavailable; using extracted wlanuserip=%s" % ip)

    wireless = network_ctx.get("link") == "wifi"
    candidates = net.build_ac_candidates(settings, portal_ctx, wireless=wireless)
    info(
        "AC candidate list for %s access: %s"
        % (
            "wireless" if wireless else "wired/non-wireless",
            ", ".join(
                "#%d[%s ac_ip=%s ac_name=%s]" % (i + 1, src, aip or "(empty)", aname or "(empty)")
                for i, (aip, aname, src) in enumerate(candidates)
            ),
        )
    )
    deadline = time.time() + max(10.0, LOGIN_WAIT)
    conflict_logout_done = bool(already_logged_out)
    idx = 0
    while idx < len(candidates) and time.time() < deadline:
        ac_ip, ac_name, source = candidates[idx]
        info(
            "trying AC candidate #%d/%d source=%s ac_ip=%s ac_name=%s"
            % (idx + 1, len(candidates), source, ac_ip or "(empty)", ac_name or "(empty)")
        )
        res = login_once(ip, ac_ip, ac_name, settings, source=source)
        if res.get("conflict") and not conflict_logout_done:
            info("session conflict detected -> logout once, then retry same AC candidate")
            logout_ok = script_logout(ip)
            conflict_logout_done = True
            time.sleep(0.5)
            if not logout_ok:
                warn("logout after session conflict did not report success; still retrying login")
            continue
        remaining = max(0.0, deadline - time.time())
        verify_for = CANDIDATE_VERIFY_WAIT if str(res.get("result")) == "1" else 1.2
        if verify_online_after_login(min(verify_for, remaining)):
            info(
                "login flow SUCCESS with candidate source=%s ac_ip=%s ac_name=%s (network reachable)"
                % (source, ac_ip or "(empty)", ac_name or "(empty)")
            )
            return True
        idx += 1
    return False


def recover_script():
    """One full recovery attempt: network -> chkstatus -> conditional logout -> login."""
    with _RECOVERY_LOCK:
        settings = config_store.load_settings()
        if not config_store.is_configured(settings):
            set_status("unconfigured")
            warn("script recovery skipped: account/password not configured")
            return False
        info(
            "recovery start: mode=%s ssid=%s isp=%s (chkstatus -> conditional logout -> AC login candidates)"
            % (
                settings.get("network_mode"),
                settings.get("ssid"),
                settings.get("isp"),
            )
        )
        set_status("recovering", mode=settings.get("network_mode"))
        touch_gate()
        network_ctx = prepare_network(settings)
        set_status(
            "recovering",
            ip=network_ctx.get("ip", ""),
            link=network_ctx.get("link", "none"),
            mode=network_ctx.get("mode", "auto"),
        )
        touch_gate()

        if check_online(timeout=3.0):
            clear_gate()
            set_status(
                "online",
                wlan_ok=network_ctx.get("link") == "wifi",
                ip=network_ctx.get("ip", ""),
                link=network_ctx.get("link", "none"),
                mode=network_ctx.get("mode", "auto"),
            )
            info("script recovery SUCCESS: network already reachable after network preparation")
            return True

        portal = net.query_chkstatus(timeout=5.0)
        _log_portal_status(portal)
        portal_ctx = net.probe_portal_context(timeout=3.0)
        _log_portal_context(portal_ctx)

        already_logged_out = False
        fake_online = bool(portal.get("parsed") and portal.get("online"))
        if fake_online and not check_online(timeout=2.5):
            info("portal reports ONLINE but internet unreachable -> stale/fake session; logout first")
            logout_ok = script_logout(ip=network_ctx.get("ip") or portal_ctx.get("user_ip"))
            already_logged_out = bool(logout_ok)
            time.sleep(0.5)
            if not (portal_ctx.get("ac_ip") or portal_ctx.get("ac_name")):
                info("re-probing portal jump after logout for dynamic AC parameters")
                portal_ctx = net.probe_portal_context(timeout=2.5)
                _log_portal_context(portal_ctx)
        elif fake_online:
            info("portal reports ONLINE and internet reachable; skip logout")
        else:
            info("portal reports OFFLINE (or unknown) -> direct login without logout")

        touch_gate()
        ok = attempt_login(
            settings,
            network_ctx=network_ctx,
            portal_ctx=portal_ctx,
            already_logged_out=already_logged_out,
        )
        if ok:
            clear_gate()
            final_ctx = get_network_context(settings) or network_ctx
            set_status(
                "online",
                wlan_ok=final_ctx.get("link") == "wifi",
                ip=final_ctx.get("ip", ""),
                link=final_ctx.get("link", "none"),
                mode=final_ctx.get("mode", "auto"),
            )
            info("script recovery SUCCESS: network reachable")
            return True
        warn(
            "script recovery FAILED: network still unreachable after %.0fs; "
            "leaving gate to expire for click fallback" % LOGIN_WAIT
        )
        final_ctx = get_network_context(settings) or network_ctx
        set_status(
            "offline",
            wlan_ok=final_ctx.get("link") == "wifi",
            ip=final_ctx.get("ip", ""),
            link=final_ctx.get("link", "none"),
            mode=final_ctx.get("mode", "auto"),
        )
        return False


def manual_recovery():
    """Tray-menu recovery: same strategy as daemon, run on demand."""
    info("manual recovery requested")
    settings = config_store.load_settings()
    if not config_store.is_configured(settings):
        set_status("unconfigured")
        warn("manual recovery skipped: account/password not configured")
        return False
    network_ctx = get_network_context(settings)
    if check_online(timeout=5.0):
        clear_gate()
        set_status(
            "online",
            wlan_ok=network_ctx.get("link") == "wifi",
            ip=network_ctx.get("ip", ""),
            link=network_ctx.get("link", "none"),
            mode=network_ctx.get("mode", "auto"),
        )
        info("manual recovery skipped: already ONLINE")
        return True
    if recover_script():
        info("manual recovery SUCCESS by script HTTP flow")
        return True
    error("manual recovery FAILED")
    return False


def status_line():
    settings = config_store.load_settings()
    ctx = get_network_context(settings)
    online = check_online(timeout=5.0)  # never gated by WLAN radio/SSID
    set_status(
        "online" if online else "offline",
        wlan_ok=ctx.get("link") == "wifi",
        ip=ctx.get("ip", ""),
        link=ctx.get("link", "none"),
        mode=ctx.get("mode", "auto"),
    )
    info(
        "status: mode=%s link=%s local_ip=%s online=%s"
        % (ctx.get("mode"), ctx.get("link"), ctx.get("ip") or "-", online)
    )
    return ctx, online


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
    _ctx, online = status_line()
    if online:
        return 0
    if recover_script():
        info("network RECOVERED by script HTTP chkstatus/login flow")
        return 0
    error("script single check failed")
    return 1


def run_daemon(interval, stop_event=None):
    info(
        "script watchdog started (interval=%.1fs, retry_gap=%.0fs, gate=%s, log=%s)"
        % (interval, RETRY_GAP, GATE_FILE, LOG_FILE)
    )
    init_settings = config_store.load_settings()
    init_ctx = get_network_context(init_settings)
    set_status(
        "starting",
        ip=init_ctx.get("ip", ""),
        link=init_ctx.get("link", "none"),
        mode=init_ctx.get("mode", "auto"),
    )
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
            settings = config_store.load_settings()
            ctx = get_network_context(settings)
            online = check_online(timeout=4.0)  # never gated by WLAN state
            mode = ctx.get("mode", "auto")
            link = ctx.get("link", "none")
            ip = ctx.get("ip", "")
            set_status(
                "online" if online else "offline",
                wlan_ok=(link == "wifi"),
                ip=ip,
                link=link,
                mode=mode,
            )

            if online:
                if last_state is not True:
                    info("network ONLINE (mode=%s link=%s ip=%s)" % (mode, link, ip or "-"))
                last_state = True
                last_try = 0.0
                if now - last_heartbeat >= 300:
                    info("heartbeat: ONLINE mode=%s link=%s ip=%s" % (mode, link, ip or "-"))
                    last_heartbeat = now
                if _sleep(interval, stop_event):
                    break
                continue

            if last_state is not False:
                # Only an online -> offline transition while the physical link
                # stays up is treated as an operator-side disconnect.  Physical
                # link loss (user unplugged/turned off Wi-Fi), explicit logout
                # and daemon shutdown are never recorded.
                if last_state is True:
                    if link in ("wired", "wifi") and ip and not config_store.manual_disconnect_recent():
                        recorded = config_store.record_operator_disconnect(link, ip)
                        if recorded:
                            info("operator disconnect event recorded: link=%s ip=%s" % (link, ip))
                        elif not config_store.disconnect_logging_enabled():
                            info(
                                "operator disconnect detected but logging is disabled: link=%s ip=%s"
                                % (link, ip)
                            )
                    elif config_store.manual_disconnect_recent():
                        info("offline after explicit user logout; not recorded as operator disconnect")
                    else:
                        info(
                            "offline without usable physical link; not recorded as operator disconnect "
                            "(link=%s ip=%s)" % (link, ip or "-")
                        )
                warn("network OFFLINE detected (mode=%s link=%s ip=%s)" % (mode, link, ip or "-"))
            last_state = False

            if last_try == 0.0 or (now - last_try) >= RETRY_GAP:
                last_try = now
                if recover_script():
                    info("network RECOVERED by script HTTP chkstatus/login flow")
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
    ap.add_argument("--login", action="store_true", help="run script login flow (chkstatus + AC candidates) and verify connectivity")
    ap.add_argument("--interval", type=float, default=DEFAULT_INTERVAL, help="online check interval seconds")
    args = ap.parse_args()
    if args.status:
        _, online = status_line()
        return 0 if online else 1
    if args.logout:
        touch_gate()
        config_store.mark_manual_disconnect("cli-logout")
        info("manual test: script logout requested (marked as user-initiated, not logged as operator disconnect)")
        return 0 if script_logout() else 1
    if args.login:
        touch_gate()
        info("manual test: script login flow requested")
        ok_login = recover_script()
        if ok_login:
            clear_gate()
            info("manual script login SUCCESS: network reachable")
            return 0
        warn("manual script login failed: network unreachable")
        return 1
    if args.once:
        return run_once()
    return run_daemon(max(1.0, args.interval))


if __name__ == "__main__":
    sys.exit(main())