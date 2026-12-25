# -*- coding: utf-8 -*-
"""Simulate the manual portal login, nothing else:

1. open the same login page URL a manual browser gets from the campus redirect:
   http://172.19.7.17/a79.htm?wlanuserip=<ip>&wlanacip=<ac>&wlanacname=<acname>
   AC parameters are extracted dynamically from the no-redirect portal jump;
   manual override > dynamic > empty (wired direct) > legacy Wi-Fi only if the
   selected adapter is confirmed wireless.
2. select the operator saved in settings (telecom/cmcc/unicom/campus)
3. fill account, fill password
4. click the login button with a real mouse event
5. wait until https://www.baidu.com is really reachable

No MAC patching, no term state editing, no suffix forcing, no hidden steps.

Exit codes: 0 = baidu reachable; 1 = failed / fake-online.
"""
import json
import os
import sys
import time
import urllib.parse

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
import network_utils as net  # noqa: E402


PORTAL_HOST = net.PORTAL_HOST
CANDIDATE_WAIT = float(os.environ.get("CAMPUS_UI_CANDIDATE_WAIT", "20"))


def get_local_ip(settings=None):
    """Selected physical adapter IP (auto=wired first / wired / wifi)."""
    if settings is None:
        settings = load_settings()
    if os.name != "nt":
        return ""
    return net.resolve_network(settings).get("ip") or ""


def build_login_url(ip=None, ac_ip="", ac_name=""):
    if ip is None:
        ip = get_local_ip()
    if not ip:
        raise RuntimeError("cannot determine local physical adapter IP for portal login URL")
    return (
        "http://%s/a79.htm?wlanuserip=%s&wlanacip=%s&wlanacname=%s"
        % (
            PORTAL_HOST,
            urllib.parse.quote(str(ip), safe=""),
            urllib.parse.quote(str(ac_ip or ""), safe=""),
            urllib.parse.quote(str(ac_name or ""), safe=""),
        )
    )


def build_login_urls():
    """Return (settings, candidates) where candidates are (url, source, ac_ip, ac_name)."""
    settings = load_settings()
    ctx = net.resolve_network(settings)
    portal_ctx = net.probe_portal_context(timeout=3.0)
    ip = ctx.get("ip") or portal_ctx.get("user_ip") or ""
    if not ip:
        raise RuntimeError("cannot determine local adapter IP or portal wlanuserip")
    wireless = ctx.get("link") == "wifi"
    log(
        "network context: mode=%s link=%s local_ip=%s wireless=%s"
        % (ctx.get("mode"), ctx.get("link"), ip, wireless)
    )
    log(
        "portal probe: http204=%s portal_http=%s ac_ip=%s ac_name=%s user_ip=%s source=%s"
        % (
            portal_ctx.get("probe_status"),
            portal_ctx.get("portal_status"),
            portal_ctx.get("ac_ip") or "(none)",
            portal_ctx.get("ac_name") or "(none)",
            portal_ctx.get("user_ip") or "(none)",
            portal_ctx.get("source") or "-",
        )
    )
    candidates = net.build_ac_candidates(settings, portal_ctx, wireless=wireless)
    urls = []
    for ac_ip, ac_name, source in candidates:
        urls.append((build_login_url(ip, ac_ip, ac_name), source, ac_ip, ac_name))
    log(
        "login candidates: "
        + ", ".join(
            "#%d[%s ac_ip=%s ac_name=%s]" % (i + 1, src, aip or "(empty)", aname or "(empty)")
            for i, (_url, src, aip, aname) in enumerate(urls)
        )
    )
    return settings, urls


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
        with open(path, "a", encoding="utf-8") as f:
            f.write(url + "\n")
    except Exception:
        pass


def _login_on_current_page(c, settings):
    """Fill and submit the currently opened portal page; returns status string."""
    st = page_state(c)
    log(
        "login page state: url=%s hasLogin=%s hasLogout=%s"
        % (st.get("url", ""), st.get("hasLogin"), st.get("hasLogout"))
    )
    if st.get("hasLogout") and not st.get("hasLogin"):
        if check_online(timeout=4.0):
            log("already online: baidu reachable")
            return "success"
        log("portal shows logout page but baidu is unreachable; fake-online -> need logout first")
        capture(c, "login_fake_online_before.png")
        return "fake_online"
    if not (st.get("hasLogin") and not st.get("hasLogout")):
        log("login form not found on this candidate page")
        capture(c, "login_unexpected_page.png")
        dump_html(c, "login_unexpected_page.html")
        return "no_form"
    if st.get("hasCaptcha"):
        log("captcha input is visible; cannot auto-solve")
        capture(c, "login_captcha_visible.png")
        return "captcha"

    account = settings["account"]
    password = settings["password"]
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
        return "isp_failed"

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
        return "fill_failed"

    # 3) real mouse click on the login button
    if not click_element(c, LOGIN_BTN_EL, "login button"):
        log("login button not found")
        capture(c, "login_button_missing.png")
        return "click_failed"

    click_time = time.time()
    while time.time() - click_time < CANDIDATE_WAIT:
        c.pump(0.5)
        if check_online(timeout=2.5):
            log("LOGIN SUCCESS: baidu reachable after %.1fs" % (time.time() - click_time))
            capture(c, "login_success.png")
            return "success"

    log("candidate login not verified: baidu unreachable within %.0fs" % CANDIDATE_WAIT)
    capture(c, "login_failed.png")
    dump_html(c, "login_failed.html")
    return "timeout"


def main():
    c = None
    try:
        settings = load_settings()
        if not settings.get("account") or not settings.get("password"):
            log("account/password not configured; open tray settings first")
            return 1
        settings, candidates = build_login_urls()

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

        for index, (login_url, source, ac_ip, ac_name) in enumerate(candidates, 1):
            log(
                "candidate #%d/%d source=%s ac_ip=%s ac_name=%s"
                % (index, len(candidates), source, ac_ip or "(empty)", ac_name or "(empty)")
            )
            log("opening manual portal login URL: %s" % login_url)
            info = navigate(c, login_url)
            c.pump(0.2)
            log(
                "login page opened: url=%s"
                % info.get("url", "")
            )
            result = _login_on_current_page(c, settings)
            if result == "success":
                return 0
            if result == "fake_online":
                return 1
            log("candidate #%d/%d did not succeed (%s); trying next AC candidate" % (index, len(candidates), result))

        log("all login candidates failed; baidu unreachable")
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