# -*- coding: utf-8 -*-
"""Simulate the manual portal login, nothing else:

1. open the same login page URL a manual browser gets from the campus redirect:
   http://172.19.7.17/a79.htm?wlanuserip=<ip>&wlanacip=<ac>&wlanacname=<acname>
2. select the operator saved in settings (telecom/cmcc/unicom/campus)
3. fill account, fill password
4. click the login button with a real mouse event
5. wait until https://www.baidu.com is really reachable

No MAC patching, no term state editing, no suffix forcing, no hidden steps.

Exit codes: 0 = baidu reachable; 1 = failed / fake-online.
"""
import ctypes
import json
import os
import socket
import sys
import time

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from portal_ui import (  # noqa: E402
    CDPError,
    EVIDENCE_DIR,
    capture,
    check_online,
    click_element,
    connect_page,
    dump_html,
    eval_js,
    log,
    navigate,
    page_state,
    redact,
    set_input,
)
from config_store import isp_label, isp_portal_value, load_settings  # noqa: E402


PORTAL_HOST = "172.19.7.17"
WLAN_AC_IP = os.environ.get("CAMPUS_WLAN_AC_IP", "172.30.20.254")
WLAN_AC_NAME = os.environ.get("CAMPUS_WLAN_AC_NAME", "Ruijie_Ac_e7b008")
FALLBACK_LOCAL_IP = os.environ.get("CAMPUS_WLAN_IP", "")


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
    which makes the portal reject login with "not this terminal".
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
            if if_type == 71:
                score += 120
            elif if_type == 6:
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
    if _is_usable_lan_ip(FALLBACK_LOCAL_IP):
        return FALLBACK_LOCAL_IP
    return ""


def build_login_url():
    ip = get_local_ip()
    if not ip:
        raise RuntimeError("cannot determine local WLAN IP for portal login URL")
    return (
        "http://%s/a79.htm?wlanuserip=%s&wlanacip=%s&wlanacname=%s"
        % (PORTAL_HOST, ip, WLAN_AC_IP, WLAN_AC_NAME)
    )


def vis_input_js(name):
    return """(function(){
        var els = Array.from(document.querySelectorAll('input[name=%s]'));
        for (var i = 0; i < els.length; i++) {
            var e = els[i];
            var r = e.getBoundingClientRect();
            var s = getComputedStyle(e);
            if (r.width > 0 && r.height > 0 && s.display != 'none' && s.visibility != 'hidden') return e;
        }
        return null;
    })()""" % json.dumps(name)


USER_EL = vis_input_js("DDDDD")
PASS_EL = vis_input_js("upass")

LOGIN_BTN_EL = """(function(){
    var cands = Array.from(document.querySelectorAll('input[name="0MKKey"]'));
    for (var i = 0; i < cands.length; i++) {
        var e = cands[i];
        var r = e.getBoundingClientRect();
        var cs = getComputedStyle(e);
        if (r.width > 0 && r.height > 0 && cs.display != 'none' && cs.visibility != 'hidden') return e;
    }
    return null;
})()"""

# Exactly what a user does: click the radio matching the saved operator.
def select_isp_js(portal_value):
    return """(function(){
    var target = %s;
    var radios = Array.from(document.querySelectorAll('input[name=network]'));
    for (var i = 0; i < radios.length; i++) {
        if (radios[i].value === target) {
            if (!radios[i].checked) radios[i].click();
            return {value: radios[i].value, checked: !!radios[i].checked};
        }
    }
    return null;
})()""" % json.dumps(portal_value)


def save_login_request(url):
    try:
        os.makedirs(EVIDENCE_DIR, exist_ok=True)
        path = os.path.join(EVIDENCE_DIR, "last_login_requests.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(url + "\n")
    except Exception:
        pass


def main():
    c = None
    try:
        c = connect_page()

        # Read-only diagnostics only: log the actual login API request.
        def on_request(params):
            try:
                url = params.get("request", {}).get("url", "")
            except Exception:
                return
            if "/eportal/portal/login" in url:
                red = redact(url)
                log("login API request: %s" % red[:420])
                save_login_request(red)

        c.on("Network.requestWillBeSent", on_request)
        c.call("Network.enable")

        login_url = build_login_url()
        log("opening manual portal login URL: %s" % login_url)
        info = navigate(c, login_url)
        c.pump(0.2)

        st = page_state(c)
        log(
            "login page opened: url=%s hasLogin=%s hasLogout=%s"
            % (info.get("url", ""), st.get("hasLogin"), st.get("hasLogout"))
        )
        if st.get("hasLogout") and not st.get("hasLogin"):
            if check_online(timeout=4.0):
                log("already online: baidu reachable")
                return 0
            log("portal shows logout page but baidu is unreachable; need logout first")
            capture(c, "login_fake_online_before.png")
            return 1
        if not (st.get("hasLogin") and not st.get("hasLogout")):
            log("login form not found")
            capture(c, "login_unexpected_page.png")
            dump_html(c, "login_unexpected_page.html")
            return 1
        if st.get("hasCaptcha"):
            log("captcha input is visible; cannot auto-solve")
            capture(c, "login_captcha_visible.png")
            return 1

        settings = load_settings()
        account = settings["account"]
        password = settings["password"]
        if not account or not password:
            log("account/password not configured; open tray settings first")
            return 1
        isp_code = settings.get("isp")
        portal_value = isp_portal_value(isp_code)

        # 1) select the saved operator, exactly like clicking its radio button
        isp = eval_js(c, select_isp_js(portal_value))
        log(
            "ISP selected: code=%s portal_value=%s result=%s"
            % (isp_code, portal_value, json.dumps(isp, ensure_ascii=True))
        )
        if not isp or not isp.get("checked"):
            log("%s radio not selected (portal_value=%s)" % (isp_label(isp_code), portal_value))
            return 1

        # 2) fill account and password from shared settings
        ok_user = set_input(c, USER_EL, account)
        ok_pass = set_input(c, PASS_EL, password)
        got_user = eval_js(c, "(function(){var e=%s;return e?e.value:'';})()" % USER_EL)
        got_pass_len = eval_js(c, "(function(){var e=%s;return e?e.value.length:0;})()" % PASS_EL)
        log(
            "form filled: user_set=%s pass_set=%s user_value=%s pass_len=%s"
            % (ok_user, ok_pass, got_user, got_pass_len)
        )
        if not ok_user or not ok_pass or got_user != account or got_pass_len != len(password):
            log("form filling verification failed")
            capture(c, "login_fill_failed.png")
            return 1

        # 3) real mouse click on the login button
        if not click_element(c, LOGIN_BTN_EL, "login button"):
            log("login button not found")
            capture(c, "login_button_missing.png")
            return 1

        click_time = time.time()
        while time.time() - click_time < 90.0:
            c.pump(0.5)
            if check_online(timeout=2.5):
                log("LOGIN SUCCESS: baidu reachable after %.1fs" % (time.time() - click_time))
                capture(c, "login_success.png")
                return 0

        log("login failed: baidu unreachable within 90s")
        capture(c, "login_failed.png")
        dump_html(c, "login_failed.html")
        return 1
    except CDPError as exc:
        log("CDP error: %s" % exc)
        return 1
    except Exception as exc:
        log("unexpected error: %s: %s" % (type(exc).__name__, exc))
        return 1
    finally:
        if c is not None:
            c.close()


if __name__ == "__main__":
    sys.exit(main())