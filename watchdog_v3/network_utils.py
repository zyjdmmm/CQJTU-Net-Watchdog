# -*- coding: utf-8 -*-
"""Shared Windows network helpers for the CQJTU Dr.COM watchdog.

All diagnostics are plain ASCII English.  The helpers cover:
  * physical adapter enumeration (Ethernet if_type=6 / Wi-Fi if_type=71),
    filtering loopback, APIPA, Clash/TUN and virtual/VPN adapters;
  * network modes: auto (wired first), wired only, wifi only;
  * bilingual (Chinese/English) netsh WLAN parsing including radio status;
  * proxy-bypassing HTTP (ProxyHandler({})) and no-redirect portal probing;
  * dynamic wlanacip / wlanacname / wlanuserip extraction and AC candidates;
  * Dr.COM chkstatus parsing (online state, IP, account, traffic, time).

This file is intentionally copied verbatim into both watchdog_script/ and
watchdog_v3/ so the formal edition and the click-fallback edition behave the
same way on Windows 10/11.
"""
import ctypes
import html
import json
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PORTAL_HOST = "172.19.7.17"
PORTAL_URL = "http://172.19.7.17/"
CHKSTATUS_URL = "http://172.19.7.17/drcom/chkstatus?callback=dr1001&v=%d&lang=zh"
PROBE_204_URL = "http://connect.rom.miui.com/generate_204"
BAIDU_URL = "https://www.baidu.com/"

# Lightweight online probe strategy:
#   * happy path: one HTTP request to generate_204 (204, zero-byte body)
#   * single transient failure: retry once after 0.6s before believing offline
#   * Baidu HTTPS is only a fallback when the 204 probe failed for non-portal
#     reasons (timeout / 5xx), so normal operation never downloads Baidu HTML
ONLINE_CONFIRM_DELAY = 0.6
LIGHT_PROBE_TIMEOUT = 2.0
BAIDU_FALLBACK_TIMEOUT = 4.0
POST_LOGIN_VERIFY_TIMEOUT = 4.5
POST_LOGIN_PROBE_GAP = 0.55
_PORTAL_MARKERS = (
    "172.19.7.17", "a79.htm", "wlanacip", "wlanacname", "wlanuserip",
    "drcom", "eportal", "portal/login",
)

# Legacy Wi-Fi AC context: ONLY used as the last fallback when the current
# connection is confirmed to be wireless.  Never used for wired Ethernet.
LEGACY_WIFI_AC_IP = "172.30.20.254"
LEGACY_WIFI_AC_NAME = "Ruijie_Ac_e7b008"

DEFAULT_NETWORK_MODE = "auto"
NETWORK_MODES = ("auto", "wired", "wifi")
NETWORK_MODE_LABELS = {
    "auto": "自动（有线优先）",
    "wired": "仅限有线",
    "wifi": "仅限无线",
}
DEFAULT_WIFI_SSID = "cqjtu-wlan"
WLAN_CONNECT_TIMEOUT = 15.0
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_VIRTUAL_WORDS = (
    "tun", "wintun", "wireguard", "tailscale", "clash", "mihomo",
    "vpn", "virtual", "hyper-v", "vethernet", "vmware", "vmnet",
    "virtualbox", "vbox", "loopback", "teredo", "isatap", "bluetooth",
    "wi-fi direct", "wifi direct", "sangfor", "npcap", "openvpn",
    "zerotier", "hamachi", "anyconnect", "fortinet", "proton", "docker",
    "wsl", "tap-windows", "ppp", "wan miniport", "pseudo", "loopback",
    "kernel debug", "meta", "sing-box", "singbox",
)


# --------------------------------------------------------------------------
# generic helpers
# --------------------------------------------------------------------------
def normalize_network_mode(mode):
    value = str(mode if mode is not None else "").strip().lower()
    return value if value in NETWORK_MODES else DEFAULT_NETWORK_MODE


def normalize_ssid(ssid):
    value = str(ssid if ssid is not None else "").strip()
    return value or DEFAULT_WIFI_SSID


def parse_ipv4(ip):
    try:
        parts = [int(x) for x in str(ip).strip().split(".")]
    except Exception:
        return None
    if len(parts) != 4 or any(p < 0 or p > 255 for p in parts):
        return None
    return tuple(parts)


def is_usable_lan_ip(ip):
    """Reject loopback, APIPA, multicast and Clash/TUN fake-IP ranges."""
    parts = parse_ipv4(ip)
    if parts is None:
        return False
    if parts[0] in (0, 127, 224, 255):
        return False
    if parts[0] == 169 and parts[1] == 254:
        return False
    if parts[0] == 198 and parts[1] in (18, 19):
        return False
    return True


def _is_virtual_description(desc):
    dlower = (desc or "").lower()
    return any(word in dlower for word in _VIRTUAL_WORDS)


def _decode_output(data):
    if isinstance(data, str):
        return data
    for enc in ("mbcs", "utf-8", "gbk"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return (data or b"").decode("utf-8", "replace")


def run_command(args, timeout=10):
    """Run a command without a console window; returns (rc, decoded output)."""
    try:
        proc = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            creationflags=NO_WINDOW,
        )
        return proc.returncode, _decode_output(proc.stdout or b"")
    except Exception as exc:
        return -1, repr(exc)


# --------------------------------------------------------------------------
# physical adapter enumeration (Windows IP Helper API)
# --------------------------------------------------------------------------
# The ctypes structure classes and argtypes must be created once.  Rebuilding
# them on every 3-second poll leaks about 16 KB per call in CPython/ctypes,
# which used to grow the long-running watchdog process to ~1.5 GB.
_ADAPTER_API = None
_ADAPTER_API_LOCK = threading.Lock()


def _get_adapter_api():
    global _ADAPTER_API
    if _ADAPTER_API is not None:
        return _ADAPTER_API
    with _ADAPTER_API_LOCK:
        if _ADAPTER_API is not None:
            return _ADAPTER_API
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
        _ADAPTER_API = (IP_ADAPTER_INFO, func, wt.ULONG)
        return _ADAPTER_API


def _win_adapter_entries():
    """Return physical-capable adapters with all usable IPv4 addresses.

    Uses GetAdaptersInfo: Type 6 = Ethernet, Type 71 = IEEE 802.11 wireless.
    Loopback / APIPA / 169.254 / Clash-TUN 198.18.0.0/15 and virtual/VPN
    descriptions are filtered out.
    """
    if os.name != "nt":
        return []
    IP_ADAPTER_INFO, func, ULONG = _get_adapter_api()
    size = ULONG(0)
    rc = func(None, ctypes.byref(size))
    if rc not in (0, 111) or size.value <= 0:
        return []
    buf = ctypes.create_string_buffer(size.value + 1024)
    sz = ULONG(len(buf))
    rc = func(ctypes.cast(buf, ctypes.c_void_p), ctypes.byref(sz))
    if rc != 0:
        return []

    def _list_ips(head):
        ips = []
        node = ctypes.pointer(head)
        while node:
            ip = node.contents.IpAddress.decode("ascii", "ignore").strip()
            if ip and ip != "0.0.0.0" and is_usable_lan_ip(ip):
                ips.append(ip)
            node = node.contents.Next
        return ips

    entries = []
    cur = ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_INFO))
    while cur:
        item = cur.contents
        desc = item.Description.decode("mbcs", "replace")
        if_type = int(item.Type)
        ips = _list_ips(item.IpAddressList)
        gws = _list_ips(item.GatewayList)
        if if_type in (6, 71) and not _is_virtual_description(desc):
            entries.append(
                {
                    "description": desc,
                    "if_type": if_type,
                    "kind": "wired" if if_type == 6 else "wifi",
                    "ips": ips,
                    "ip": ips[0] if ips else "",
                    "gateway": gws[0] if gws else "",
                }
            )
        cur = item.Next
    return entries


def list_physical_adapters():
    """Return normalized physical adapters (Ethernet and Wi-Fi only)."""
    adapters = []
    for item in _win_adapter_entries():
        adapters.append(dict(item))
    if not adapters and os.name != "nt":
        # Minimal non-Windows fallback, kept only for local unit tests/import.
        try:
            _, _, ips = socket.gethostbyname_ex(socket.gethostname())
            for ip in ips:
                if is_usable_lan_ip(ip):
                    adapters.append(
                        {
                            "description": "host",
                            "if_type": 0,
                            "kind": "other",
                            "ips": [ip],
                            "ip": ip,
                            "gateway": "",
                        }
                    )
        except Exception:
            pass
    return adapters


def _adapter_score(adapter):
    score = 0
    if adapter.get("gateway") and is_usable_lan_ip(adapter.get("gateway")):
        score += 80
    parts = parse_ipv4(adapter.get("ip") or "")
    if parts and (
        parts[0] == 10
        or (parts[0] == 172 and 16 <= parts[1] <= 31)
        or (parts[0] == 192 and parts[1] == 168)
    ):
        score += 20
    return score


def _best_adapters(adapters, kind):
    items = [a for a in adapters if a.get("kind") == kind and a.get("ip")]
    items.sort(key=_adapter_score, reverse=True)
    return items


def resolve_network(settings=None, adapters=None):
    """Select the active adapter according to network_mode.

    auto  : wired Ethernet first, wireless only when no valid wired IP;
    wired : only if_type=6 Ethernet;
    wifi  : only if_type=71 wireless.
    """
    settings = settings or {}
    mode = normalize_network_mode(settings.get("network_mode"))
    if adapters is None:
        adapters = list_physical_adapters()
    wired = _best_adapters(adapters, "wired")
    wifi = _best_adapters(adapters, "wifi")
    selected = None
    if mode == "wired":
        selected = wired[0] if wired else None
    elif mode == "wifi":
        selected = wifi[0] if wifi else None
    else:
        selected = wired[0] if wired else (wifi[0] if wifi else None)
    link = selected.get("kind") if selected else "none"
    return {
        "mode": mode,
        "link": link,
        "ip": selected.get("ip", "") if selected else "",
        "adapter": selected.get("description", "") if selected else "",
        "gateway": selected.get("gateway", "") if selected else "",
        "wired_ip": wired[0].get("ip", "") if wired else "",
        "wired_adapter": wired[0].get("description", "") if wired else "",
        "wifi_ip": wifi[0].get("ip", "") if wifi else "",
        "wifi_adapter": wifi[0].get("description", "") if wifi else "",
        "adapters": adapters,
    }


# --------------------------------------------------------------------------
# WLAN parsing / association (bilingual English + Chinese Windows)
# --------------------------------------------------------------------------
def _radio_off(raw_text, kind):
    text = raw_text or ""
    if kind == "software":
        en = re.search(
            r"(?i)\bsoftware\b\s*[:：]?\s*(?:status\s*[:：]?\s*)?(off|disabled)\b",
            text,
        )
        zh = re.search(r"软件\s*(?:状态)?\s*[:：]?\s*(已关闭|关闭|禁用|关)(?:\s|$|[\r\n])", text)
        return bool(en or zh)
    en = re.search(
        r"(?i)\bhardware\b\s*[:：]?\s*(?:status\s*[:：]?\s*)?(off|disabled)\b",
        text,
    )
    zh = re.search(r"硬件\s*(?:状态)?\s*[:：]?\s*(已关闭|关闭|禁用|关)(?:\s|$|[\r\n])", text)
    return bool(en or zh)


def parse_wlan_interfaces(text):
    """Parse `netsh wlan show interfaces` on English or Chinese Windows.

    Returns a list of dicts: name, state, ssid, connected, software_off,
    hardware_off, radio_off, has_radio_info, raw.
    """
    blocks = []
    current = None

    def _new_block(name=""):
        return {
            "name": name,
            "state": "",
            "ssid": "",
            "connected": False,
            "software_off": False,
            "hardware_off": False,
            "radio_off": False,
            "has_radio_info": False,
            "raw": [],
        }

    for raw_line in (text or "").splitlines():
        line = raw_line.rstrip("\r\n")
        m_name = re.match(r"^\s*(?:Name|名称)\s*:\s*(.+?)\s*$", line, re.I)
        if m_name:
            if current is not None:
                blocks.append(current)
            current = _new_block(m_name.group(1).strip())
            continue
        if current is None:
            continue
        current["raw"].append(line)
        m_state = re.match(r"^\s*(?:State|状态)\s*:\s*(.+?)\s*$", line, re.I)
        if m_state:
            current["state"] = m_state.group(1).strip()
            current["connected"] = current["state"].lower() in ("connected", "已连接")
            continue
        m_ssid = re.match(r"^\s*SSID\s*:\s*(.+?)\s*$", line)
        if m_ssid:
            current["ssid"] = m_ssid.group(1).strip()
            continue
        if re.search(r"(?i)\b(?:radio\s+status|software|hardware)\b", line) or re.search(
            r"无线电状态|软件|硬件", line
        ):
            current["has_radio_info"] = True

    if current is not None:
        blocks.append(current)
    for block in blocks:
        raw_text = "\n".join(block.pop("raw", []))
        block["software_off"] = _radio_off(raw_text, "software")
        block["hardware_off"] = _radio_off(raw_text, "hardware")
        block["radio_off"] = bool(block["software_off"] or block["hardware_off"])
        if not block["has_radio_info"]:
            # Some drivers omit the radio block while radio is on; detect only
            # explicit Off markers instead of assuming a problem.
            block["has_radio_info"] = bool(
                block["software_off"] or block["hardware_off"]
            )
    return blocks


def query_wlan_interfaces():
    """Run netsh and parse all WLAN interface blocks."""
    rc, out = run_command(["netsh", "wlan", "show", "interfaces"], timeout=8)
    blocks = parse_wlan_interfaces(out) if out else []
    return {
        "ok": rc == 0 and bool(blocks),
        "rc": rc,
        "raw": out,
        "interfaces": blocks,
        "error": "" if rc == 0 else (out or "")[:200],
    }


def select_wlan_interface(blocks, ssid=None):
    """Pick the best interface: connected target > any connected > non-radio-off > first."""
    if not blocks:
        return None
    target = (ssid or "").strip().lower()
    if target:
        for b in blocks:
            if b.get("connected") and b.get("ssid", "").lower() == target and not b.get("radio_off"):
                return b
    for b in blocks:
        if b.get("connected") and not b.get("radio_off"):
            return b
    for b in blocks:
        if not b.get("radio_off"):
            return b
    return blocks[0]


def ensure_wlan_connected(settings=None, logger_info=None, logger_warn=None):
    """Bring up the configured SSID only when Wi-Fi radio is actually usable.

    Returns (ok, detail).  Never calls netsh wlan connect when Software/Hardware
    radio is Off, and never waits 25 seconds on a failed netsh connect.
    """
    settings = settings or {}
    ssid = normalize_ssid(settings.get("ssid"))
    info = logger_info or (lambda _msg: None)
    warn = logger_warn or (lambda _msg: None)

    status = query_wlan_interfaces()
    blocks = status.get("interfaces") or []
    if not status.get("ok"):
        detail = "wlan interface unavailable rc=%s out=%s" % (
            status.get("rc"),
            (status.get("error") or "").replace("\n", " ")[:140],
        )
        warn("WLAN check failed: %s; skipping netsh wlan connect" % detail)
        return False, detail

    usable = [b for b in blocks if not b.get("radio_off")]
    if not usable:
        software_off = any(b.get("software_off") for b in blocks)
        hardware_off = any(b.get("hardware_off") for b in blocks)
        names = ",".join((b.get("name") or "?") for b in blocks)
        detail = (
            "wlan radio off (software_off=%s hardware_off=%s interfaces=%s)"
            % (software_off, hardware_off, names)
        )
        warn(
            "WLAN radio OFF: %s; skipping netsh wlan connect "
            "(avoids 0x80342002 retry/wait)" % detail
        )
        return False, detail

    iface = select_wlan_interface(usable, ssid)
    iface_name = iface.get("name") or "WLAN"
    if iface.get("connected") and iface.get("ssid", "").lower() == ssid.lower():
        detail = "already connected ssid=%s interface=%s" % (iface.get("ssid"), iface_name)
        info("WLAN %s; skipping netsh connect" % detail)
        return True, detail

    if iface.get("connected") and iface.get("ssid"):
        info(
            "WLAN connected to other ssid=%r; disconnecting interface=%s"
            % (iface.get("ssid"), iface_name)
        )
        run_command(["netsh", "wlan", "disconnect", "interface=%s" % iface_name], timeout=6)
        time.sleep(0.4)

    info(
        "connecting WLAN interface=%s ssid=%r (software_off=False hardware_off=False)"
        % (iface_name, ssid)
    )
    rc, out = run_command(
        [
            "netsh",
            "wlan",
            "connect",
            "name=%s" % ssid,
            "ssid=%s" % ssid,
            "interface=%s" % iface_name,
        ],
        timeout=12,
    )
    if rc != 0:
        hint = ""
        if "0x80342002" in (out or "") or "80342002" in (out or ""):
            hint = " [0x80342002: WLAN radio off or driver rejected connect]"
        detail = "netsh wlan connect failed rc=%s%s out=%s" % (
            rc,
            hint,
            (out or "").replace("\n", " ")[:180],
        )
        warn("WLAN connect failed: %s; not waiting" % detail)
        return False, detail

    deadline = time.time() + WLAN_CONNECT_TIMEOUT
    while time.time() < deadline:
        time.sleep(1.0)
        cur = query_wlan_interfaces()
        cur_blocks = cur.get("interfaces") or []
        if cur_blocks and all(b.get("radio_off") for b in cur_blocks):
            detail = "wlan radio turned off while connecting"
            warn("WLAN connect aborted: %s" % detail)
            return False, detail
        chosen = select_wlan_interface(cur_blocks, ssid)
        if (
            chosen
            and chosen.get("connected")
            and chosen.get("ssid", "").lower() == ssid.lower()
        ):
            detail = "connected ssid=%s interface=%s" % (chosen.get("ssid"), chosen.get("name"))
            info("WLAN connected: %s" % detail)
            return True, detail
    detail = "timeout waiting for wlan ssid=%s after %.0fs" % (ssid, WLAN_CONNECT_TIMEOUT)
    warn("WLAN %s" % detail)
    return False, detail


# --------------------------------------------------------------------------
# proxy-bypassing HTTP + captive portal redirect probing
# --------------------------------------------------------------------------
class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_HTTP_OPENER_LOCK = threading.Lock()
_HTTP_OPENER_CACHE = {}


def _get_http_opener(follow_redirects=False, verify_ssl=True):
    """Build each stateless opener once.

    urllib's default build_opener() constructs a new SSL context and handler
    chain; doing that every poll wastes CPU and retained memory.  The builder
    itself is part of the cache key so test monkeypatching still works.
    """
    builder = urllib.request.build_opener
    key = (builder, bool(follow_redirects), bool(verify_ssl))
    with _HTTP_OPENER_LOCK:
        opener = _HTTP_OPENER_CACHE.get(key)
        if opener is not None:
            return opener
        handlers = [urllib.request.ProxyHandler({})]
        if not verify_ssl:
            handlers.append(
                urllib.request.HTTPSHandler(context=ssl._create_unverified_context())
            )
        if not follow_redirects:
            handlers.append(_NoRedirectHandler())
        opener = builder(*handlers)
        if len(_HTTP_OPENER_CACHE) > 16:
            _HTTP_OPENER_CACHE.clear()
        _HTTP_OPENER_CACHE[key] = opener
        return opener


def http_fetch(url, timeout=5.0, headers=None, follow_redirects=False, cookie_jar=None, verify_ssl=True):
    """HTTP GET that always bypasses system proxy (ProxyHandler({})).

    Returns dict: status (0 on transport error), headers (lower-case keys),
    body, error.
    """
    hdrs = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0"
        ),
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept-Encoding": "identity",
        "Connection": "close",
    }
    if headers:
        hdrs.update(headers)
    if cookie_jar is None:
        opener = _get_http_opener(follow_redirects, verify_ssl)
    else:
        handlers = [urllib.request.ProxyHandler({})]
        if not verify_ssl:
            handlers.append(
                urllib.request.HTTPSHandler(context=ssl._create_unverified_context())
            )
        if not follow_redirects:
            handlers.append(_NoRedirectHandler())
        handlers.append(urllib.request.HTTPCookieProcessor(cookie_jar))
        opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, headers=hdrs)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(65536)
            return {
                "status": int(resp.status),
                "headers": {k.lower(): v for k, v in resp.headers.items()},
                "body": raw.decode("utf-8", "replace"),
                "error": "",
            }
    except urllib.error.HTTPError as exc:
        headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
        try:
            raw = exc.read(65536)
        except Exception:
            raw = b""
        finally:
            try:
                exc.close()
            except Exception:
                pass
        return {
            "status": int(exc.code),
            "headers": headers,
            "body": raw.decode("utf-8", "replace"),
            "error": "",
        }
    except Exception as exc:
        return {"status": 0, "headers": {}, "body": "", "error": repr(exc)}


def probe_generate_204(timeout=2.5):
    """Captive portal probe using ProxyHandler({}) and no redirect following."""
    res = http_fetch(PROBE_204_URL, timeout=timeout, follow_redirects=False)
    res["online_204"] = res.get("status") == 204
    res["location"] = res.get("headers", {}).get("location", "")
    return res


def probe_online_light(timeout=LIGHT_PROBE_TIMEOUT):
    """Cheap online probe.

    A healthy network returns HTTP 204 with an empty body.  When Dr.COM kicks
    the session, generate_204 is intercepted and returns 302 to the campus
    portal (or a portal HTML page), which marks ``portal=True``.
    """
    res = probe_generate_204(timeout=timeout)
    status = int(res.get("status") or 0)
    location = str(res.get("location") or "")
    body = str(res.get("body") or "")
    text = (location + "\n" + body).lower()
    portal = bool(status and status != 204 and any(m in text for m in _PORTAL_MARKERS))
    return {
        "online": status == 204,
        "portal": portal,
        "status": status,
        "location": location,
        "error": res.get("error", ""),
    }


def baidu_reachable(timeout=BAIDU_FALLBACK_TIMEOUT):
    """Fallback reachability check; only used when the 204 probe is ambiguous."""
    res = http_fetch(BAIDU_URL, timeout=timeout, headers={"Accept": "*/*"}, verify_ssl=False)
    return res.get("status") == 200 and "baidu" in str(res.get("body") or "").lower()


def check_online_resilient(timeout=LIGHT_PROBE_TIMEOUT, confirm_delay=ONLINE_CONFIRM_DELAY,
                           baidu_timeout=BAIDU_FALLBACK_TIMEOUT, sleep_fn=None, log_fn=None):
    """Online check with debounce against transient packet loss.

    1. probe generate_204 (tiny HTTP request, zero-byte 204)
    2. if it fails, retry once after ~0.6s; one success means ONLINE and no
       reconnection is triggered
    3. if both probes were explicitly intercepted by the portal, declare
       OFFLINE without touching Baidu
    4. otherwise (timeout/5xx/non-portal response) use one Baidu HTTPS check
       as a fallback so a Miui 204 endpoint issue never causes a false outage
    """
    sleep_fn = sleep_fn or time.sleep
    first = probe_online_light(timeout=timeout)
    if first["online"]:
        return True
    if sleep_fn:
        sleep_fn(confirm_delay)
    second = probe_online_light(timeout=timeout)
    if second["online"]:
        if log_fn:
            log_fn("transient probe failure ignored: confirmation probe returned 204")
        return True
    if first["portal"] and second["portal"]:
        if log_fn:
            log_fn("portal intercept confirmed by two 204 probes -> offline")
        return False
    ok = baidu_reachable(timeout=baidu_timeout)
    if log_fn:
        log_fn("204 probe ambiguous (status=%s); baidu fallback online=%s"
               % (second.get("status"), ok))
    return ok


def verify_online_after_login(timeout_seconds=POST_LOGIN_VERIFY_TIMEOUT, sleep_fn=None,
                              cancel_fn=None):
    """Post-login verification using the lightweight 204 probe.

    Polls generate_204 until it returns 204 (the real proof that the session
    is authorized and internet works).  Baidu is only consulted once at the
    end when every probe failed for non-portal reasons (e.g. probe endpoint
    temporarily unreachable), never in the normal polling loop.
    """
    sleep_fn = sleep_fn or time.sleep
    deadline = time.time() + max(0.6, float(timeout_seconds))
    had_non_portal_failure = False
    while True:
        if cancel_fn and cancel_fn():
            return False
        remaining = max(0.5, deadline - time.time())
        probe = probe_online_light(timeout=min(LIGHT_PROBE_TIMEOUT, remaining))
        if probe["online"]:
            return True
        if not probe["portal"]:
            had_non_portal_failure = True
        remaining = deadline - time.time()
        if remaining <= 0.05:
            break
        sleep_fn(min(POST_LOGIN_PROBE_GAP, remaining))
    if had_non_portal_failure and float(timeout_seconds) >= 3.0:
        return baidu_reachable(timeout=3.0)
    return False


def portal_reachable(timeout=2.0):
    """True when the portal host answers (any HTTP status), via no proxy."""
    res = http_fetch(PORTAL_URL, timeout=timeout, follow_redirects=False)
    ok = res.get("status", 0) > 0
    return ok, res


def extract_portal_context(location, body):
    """Extract wlanacip / wlanacname / wlanuserip from Location or body."""
    result = {"ac_ip": "", "ac_name": "", "user_ip": "", "source": ""}
    sources = [("location", location or ""), ("body", body or "")]

    # Hidden input tags: <input name="wlanacip" value="...">
    input_tag_re = re.compile(
        r"(?is)<input\b[^>]*\bname\s*=\s*[\"']?(wlanacip|wlanacname|wlanuserip)[\"']?"
        r"[^>]*\bvalue\s*=\s*[\"']?([^\"'\s>]+)"
    )
    # Query string / JS assignment / JSON: wlanacip=... or "wlanacip":"..."
    pair_re = re.compile(
        r"(?i)[\"']?\b(wlanacip|wlanacname|wlanuserip)\b[\"']?\s*[:=]\s*[\"']?"
        r"([^&\"'\s<>?#\\,;]+)"
    )
    key_map = {
        "wlanacip": "ac_ip",
        "wlanacname": "ac_name",
        "wlanuserip": "user_ip",
    }

    for source_name, raw_text in sources:
        if not raw_text:
            continue
        text = html.unescape(urllib.parse.unquote(str(raw_text)))
        text = text.replace("&amp;", "&").replace("\\/", "/").replace("\\u0026", "&")
        # Query string / JS assignment values win over static hidden inputs
        # when a page contains both.
        for key, value in pair_re.findall(text):
            field = key_map[key.lower()]
            if not result[field]:
                result[field] = html.unescape(urllib.parse.unquote(value)).strip()
        for key, value in input_tag_re.findall(text):
            field = key_map[key.lower()]
            if not result[field]:
                result[field] = html.unescape(urllib.parse.unquote(value)).strip()
        if any(result.values()):
            if not result["source"]:
                result["source"] = source_name
            if result["ac_ip"] or result["ac_name"] or result["user_ip"]:
                # Do not stop early: Location has the most reliable values, and
                # body fallback fills any missing field next.
                pass

    # sanitize / validate extracted values
    ac_ip = result["ac_ip"].strip()
    if ac_ip and (parse_ipv4(ac_ip) is None or ac_ip == "0.0.0.0"):
        result["ac_ip"] = ""
    user_ip = result["user_ip"].strip()
    if user_ip and (parse_ipv4(user_ip) is None or user_ip == "0.0.0.0"):
        result["user_ip"] = ""
    ac_name = result["ac_name"].strip()
    if ac_name:
        # stop at obvious HTML/JS leftovers
        ac_name = re.split(r"[<>\"'\\\s]", ac_name, maxsplit=1)[0]
        if len(ac_name) > 128:
            ac_name = ac_name[:128]
    result["ac_name"] = ac_name
    return result


def probe_portal_context(timeout=3.0):
    """No-redirect probe of the captive portal jump and portal root page.

    Tries generate_204 first (captive portal 302 Location usually contains the
    exact a79.htm URL), then http://172.19.7.17/ for body/JS parameters.
    """
    result = {
        "ac_ip": "",
        "ac_name": "",
        "user_ip": "",
        "source": "",
        "probe_status": 0,
        "probe_location": "",
        "portal_status": 0,
    }
    probe = probe_generate_204(timeout=timeout)
    result["probe_status"] = probe.get("status", 0)
    result["probe_location"] = probe.get("location", "")
    found = extract_portal_context(probe.get("location", ""), probe.get("body", ""))
    for key in ("ac_ip", "ac_name", "user_ip", "source"):
        if found.get(key) and not result.get(key):
            result[key] = found[key]

    portal = http_fetch(PORTAL_URL, timeout=timeout, follow_redirects=False)
    result["portal_status"] = portal.get("status", 0)
    portal_loc = portal.get("headers", {}).get("location", "")
    found2 = extract_portal_context(portal_loc, portal.get("body", ""))
    for key in ("ac_ip", "ac_name", "user_ip"):
        if found2.get(key) and not result.get(key):
            result[key] = found2[key]
            if not result.get("source"):
                result["source"] = "portal_" + str(found2.get("source") or "body")
    return result


def build_ac_candidates(settings=None, portal_context=None, wireless=False):
    """Ordered (ac_ip, ac_name, source) candidates.

    AC parameters are always automatic: dynamically extracted AC -> ("", "")
    -> legacy Wi-Fi AC (legacy only when the access is confirmed wireless).
    """
    portal_context = portal_context or {}
    candidates = []
    seen = set()

    def add(ip, name, source):
        ip = str(ip or "").strip()
        name = str(name or "").strip()
        if (ip, name) in seen:
            return
        seen.add((ip, name))
        candidates.append((ip, name, source))

    dyn_ip = str(portal_context.get("ac_ip") or "").strip()
    dyn_name = str(portal_context.get("ac_name") or "").strip()
    if dyn_ip or dyn_name:
        add(dyn_ip, dyn_name, "portal")

    add("", "", "empty")

    if wireless:
        add(LEGACY_WIFI_AC_IP, LEGACY_WIFI_AC_NAME, "legacy_wifi")

    return candidates


# --------------------------------------------------------------------------
# Dr.COM chkstatus parsing
# --------------------------------------------------------------------------
def parse_jsonp(text):
    s = (text or "").strip()
    try:
        start = s.find("{")
        end = s.rfind("}")
        if start >= 0 and end > start:
            obj = json.loads(s[start:end + 1])
            return obj if isinstance(obj, dict) else {}
    except Exception:
        pass
    return {}


def _safe_int(value, default=None):
    try:
        number = int(value)
    except Exception:
        return default
    if number in (4294967295, -1):
        return default
    return number


def mask_account(account):
    text = str(account or "").strip()
    if not text:
        return ""
    if "@" in text:
        user, suffix = text.split("@", 1)
        if len(user) <= 4:
            masked = user[:1] + "***"
        else:
            masked = user[:4] + "***"
        return masked + "@" + suffix
    return text[:4] + "***" if len(text) > 4 else "***"


def parse_chkstatus_body(text):
    """Parse chkstatus JSONP: real online state, IP, account, flow, online time."""
    obj = parse_jsonp(text)
    result = {
        "parsed": bool(obj),
        "online": False,
        "result": obj.get("result") if obj else None,
        "ip": "",
        "account": "",
        "used_flow": None,
        "online_seconds": None,
        "raw": obj,
    }
    if not obj:
        return result

    ip = ""
    for key in ("v4ip", "v46ip", "ss5", "lip"):
        val = str(obj.get(key) or "").strip()
        if val and is_usable_lan_ip(val):
            ip = val
            break
    account = str(obj.get("uid") or obj.get("AC") or "").strip()

    res_val = obj.get("result")
    try:
        res_int = int(res_val)
    except Exception:
        res_int = 0
    # result=1 alone can be a placeholder; require an account or a real IP too.
    online = res_int == 1 and bool(account or ip)

    used_flow = None
    for key in ("flow", "actdf", "actuf"):
        val = _safe_int(obj.get(key))
        if val is not None:
            used_flow = val
            break
    online_seconds = None
    for key in ("time", "actt", "oltime"):
        val = _safe_int(obj.get(key))
        if val is not None:
            online_seconds = val
            break

    result.update(
        {
            "online": online,
            "ip": ip,
            "account": account,
            "used_flow": used_flow,
            "online_seconds": online_seconds,
        }
    )
    return result


def format_bytes(num):
    try:
        num = float(num)
    except Exception:
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024.0 or unit == "TB":
            return "%.1f%s" % (num, unit) if unit != "B" else "%d%s" % (int(num), unit)
        num /= 1024.0
    return "?"


def format_duration(seconds):
    try:
        seconds = int(max(0, seconds))
    except Exception:
        return "?"
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return "%02d:%02d:%02d" % (h, m, s)


def query_chkstatus(timeout=5.0):
    """GET /drcom/chkstatus via ProxyHandler({}) without redirects."""
    v = int(500 + time.time() * 1000) % 100000
    url = CHKSTATUS_URL % v
    res = http_fetch(url, timeout=timeout, follow_redirects=False, headers={"Referer": PORTAL_URL})
    parsed = parse_chkstatus_body(res.get("body", ""))
    parsed["http_status"] = res.get("status", 0)
    parsed["error"] = res.get("error", "")
    return parsed


# --------------------------------------------------------------------------
# high-level network preparation
# --------------------------------------------------------------------------
def prepare_network(settings=None, logger_info=None, logger_warn=None):
    """Resolve network according to mode; only touch WLAN when allowed/needed.

    Rules:
      * wired mode never calls netsh wlan;
      * auto mode skips netsh wlan if a valid wired IP exists, or if the
        portal is already reachable / target Wi-Fi is already associated;
      * Wi-Fi radio Off (Software/Hardware) is detected before netsh connect
        and skipped immediately with a clear log message.
    """
    settings = settings or {}
    info = logger_info or (lambda _msg: None)
    warn = logger_warn or (lambda _msg: None)
    mode = normalize_network_mode(settings.get("network_mode"))
    ssid = normalize_ssid(settings.get("ssid"))
    ctx = resolve_network(settings)
    info(
        "network resolve: mode=%s link=%s ip=%s wired_ip=%s wifi_ip=%s adapter=%s"
        % (
            mode,
            ctx.get("link"),
            ctx.get("ip") or "-",
            ctx.get("wired_ip") or "-",
            ctx.get("wifi_ip") or "-",
            ctx.get("adapter") or "-",
        )
    )

    if mode == "wired":
        if ctx.get("wired_ip"):
            info("network mode=wired: using wired adapter ip=%s; WLAN connect skipped" % ctx["wired_ip"])
        else:
            warn("network mode=wired: no valid wired Ethernet IP found; WLAN connect skipped")
        return resolve_network(settings)

    if mode == "auto" and ctx.get("wired_ip"):
        info(
            "network mode=auto: wired adapter available ip=%s (%s); skipping WLAN connect"
            % (ctx["wired_ip"], ctx.get("wired_adapter") or "ethernet")
        )
        return resolve_network(settings)

    # No wired IP (or wifi mode): if already associated to target + usable IP,
    # or portal is reachable, avoid unnecessary/forced netsh connect.
    wstatus = query_wlan_interfaces()
    wblocks = wstatus.get("interfaces") or []
    chosen = select_wlan_interface(wblocks, ssid)
    target_connected = bool(
        chosen
        and chosen.get("connected")
        and chosen.get("ssid", "").lower() == ssid.lower()
        and not chosen.get("radio_off")
    )
    if target_connected and ctx.get("wifi_ip"):
        info(
            "WLAN already associated ssid=%s interface=%s ip=%s; skipping netsh connect"
            % (chosen.get("ssid"), chosen.get("name"), ctx.get("wifi_ip"))
        )
        return resolve_network(settings)

    reachable, pres = portal_reachable(timeout=2.0)
    if reachable and (ctx.get("ip") or mode == "auto"):
        info(
            "portal %s reachable (http=%s); skipping netsh wlan connect"
            % (PORTAL_HOST, pres.get("status"))
        )
        return resolve_network(settings)

    ok, detail = ensure_wlan_connected(settings, logger_info=info, logger_warn=warn)
    info("ensure_wlan_connected -> ok=%s detail=%s" % (ok, detail))
    return resolve_network(settings)