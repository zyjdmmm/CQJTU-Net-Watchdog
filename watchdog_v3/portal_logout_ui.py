# -*- coding: utf-8 -*-
"""Simulate manual portal logout in a real browser (Edge + CDP mouse clicks).

Flow: open http://172.19.7.17/ -> click logout button -> click confirm
button in the layui dialog. This is a real user-like UI action.
Exit codes: 0 = logged out / already logged out; 1 = failed to log out.
"""
import os
import sys
import time

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from portal_ui import (  # noqa: E402
    CDPError,
    PORTAL_URL,
    capture,
    click_element,
    connect_page,
    log,
    navigate,
    page_state,
)

LOGOUT_EL = """(function(){
    var cands = [
        document.querySelector('input[name=logout]'),
        document.querySelector('a[onclick*="wc("]'),
        document.querySelector('button[name=logout]'),
        document.querySelector('input[value*="\\u6ce8"]')
    ];
    for (var i = 0; i < cands.length; i++) {
        var e = cands[i];
        if (!e) continue;
        var r = e.getBoundingClientRect();
        var cs = getComputedStyle(e);
        if (r.width > 0 && r.height > 0 && cs.display != 'none' && cs.visibility != 'hidden') return e;
    }
    return null;
})()"""

CONFIRM_EL = """(function(){
    var cands = document.querySelectorAll('.layui-layer-dialog .layui-layer-btn0, .layui-layer-btn0, .layui-layer-dialog a, .layui-layer-dialog button, .layui-layer-btn a, button');
    var re = /\\u786e\\u5b9a|\\u786e\\u8ba4|OK/i;
    for (var i = 0; i < cands.length; i++) {
        var e = cands[i];
        var r = e.getBoundingClientRect();
        var cs = getComputedStyle(e);
        if (r.width <= 0 || r.height <= 0 || cs.display == 'none' || cs.visibility == 'hidden') continue;
        var t = (e.innerText || e.value || '') + '';
        if (e.classList && e.classList.contains('layui-layer-btn0')) return e;
        if (re.test(t)) return e;
    }
    return null;
})()"""


def main():
    c = None
    try:
        c = connect_page()
        info = navigate(c, PORTAL_URL)
        st = page_state(c)
        log("logout UI opened: url=%s ready_title_len=%d" % (info.get("url", ""), len(info.get("title", ""))))
        log(
            "page state: hasLogout=%s hasLogin=%s"
            % (st.get("hasLogout"), st.get("hasLogin"))
        )
        if not st.get("hasLogout"):
            if st.get("hasLogin"):
                log("already logged out (login form present)")
                capture(c, "logout_already_logged_out.png")
                return 0
            log("logout button not present and login form not detected")
            capture(c, "logout_unknown_page.png")
            return 1

        if not click_element(c, LOGOUT_EL, "logout button"):
            capture(c, "logout_button_missing.png")
            return 1
        time.sleep(1.2)
        c.pump(1.0)

        capture(c, "logout_01_after_first_click.png")
        confirm_clicked = False
        wait_end = time.time() + 8.0
        while time.time() < wait_end:
            if click_element(c, CONFIRM_EL, "confirm logout dialog"):
                confirm_clicked = True
                break
            c.pump(0.5)
            time.sleep(0.5)
        if not confirm_clicked:
            capture(c, "logout_confirm_missing.png")
            return 1
        log("logout confirm clicked; waiting for session teardown")
        capture(c, "logout_02_after_confirm.png")

        confirmed = False
        end = time.time() + 8.0
        while time.time() < end:
            c.pump(0.5)
            time.sleep(0.4)
            st2 = page_state(c)
            if st2.get("hasLogin") and not st2.get("hasLogout"):
                confirmed = True
                break
        if confirmed:
            log("logout confirmed: portal now shows login form")
        else:
            log("logout confirm clicked; login form not yet observed (network may be cut)")
        capture(c, "logout_03_final.png")
        return 0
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