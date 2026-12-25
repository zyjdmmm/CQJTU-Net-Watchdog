# -*- coding: utf-8 -*-
"""Shared CDP / Edge helpers for the Dr.COM portal UI automation.

All console output is ASCII/English on purpose.
"""
import base64
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request

import websocket

SOURCE_DIR = os.path.dirname(os.path.abspath(__file__))
# In a PyInstaller EXE, __file__ lives in the temporary _MEIPASS directory.
# Keep logs, Edge profile and browser evidence next to the EXE instead.
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = SOURCE_DIR
RESOURCE_DIR = getattr(sys, "_MEIPASS", SOURCE_DIR)
CDP_PORT = 9335
EDGE_PATH = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PROFILE_DIR = os.path.join(BASE_DIR, "edge_profile_v2")
EVIDENCE_DIR = os.path.join(BASE_DIR, "browser_evidence")

PORTAL_URL = "http://172.19.7.17/"
PORTAL_CHKSTATUS = "http://172.19.7.17/drcom/chkstatus?callback=dr1001&v=12345&lang=zh"
BAIDU_URL = "https://www.baidu.com/"


def now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def log(msg):
    line = "[%s] %s" % (now_str(), msg)
    try:
        if sys.stdout is not None:
            print(line, flush=True)
    except Exception:
        pass


def redact(text):
    s = str(text)
    s = re.sub(r"(upass|user_password|password)=([^&]*)", r"\1=***", s, flags=re.I)
    return s


def _opener_no_proxy(ssl_unverified=False):
    """Always bypass system proxy for portal / external probe requests."""
    handlers = [urllib.request.ProxyHandler({})]
    if ssl_unverified:
        handlers.append(urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
    return urllib.request.build_opener(*handlers)


def check_online(timeout=5.0):
    """Real reachability test through ProxyHandler({}). Only this counts as restored."""
    req = urllib.request.Request(
        BAIDU_URL,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    )
    try:
        with _opener_no_proxy(ssl_unverified=True).open(req, timeout=timeout) as resp:
            body = resp.read(4096).decode("utf-8", "ignore").lower()
            return resp.status == 200 and "baidu" in body
    except Exception:
        return False


class CDPError(Exception):
    pass


class CDP(object):
    def __init__(self, ws_url, timeout=10.0):
        self.ws = websocket.create_connection(ws_url, timeout=timeout)
        self.ws.settimeout(0.2)
        self.next_id = 0
        self.handlers = {}

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass

    def on(self, method, handler):
        self.handlers.setdefault(method, []).append(handler)

    def _dispatch(self, msg):
        method = msg.get("method")
        params = msg.get("params", {})
        for handler in list(self.handlers.get(method, [])):
            try:
                handler(params)
            except Exception:
                pass

    def send_raw(self, method, params=None):
        self.next_id += 1
        mid = self.next_id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        return mid

    def call(self, method, params=None, timeout=20.0):
        mid = self.send_raw(method, params)
        end = time.time() + timeout
        while time.time() < end:
            try:
                raw = self.ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            except Exception as exc:
                raise CDPError("ws recv error: %s" % exc)
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if msg.get("id") == mid:
                if "error" in msg:
                    raise CDPError("%s failed: %s" % (method, msg["error"]))
                return msg.get("result", {})
            if "method" in msg:
                self._dispatch(msg)
        raise CDPError("%s timed out after %.1fs" % (method, timeout))

    def pump(self, timeout=0.4):
        end = time.time() + timeout
        self.ws.settimeout(0.2)
        while time.time() < end:
            try:
                raw = self.ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            except Exception:
                break
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if "method" in msg:
                self._dispatch(msg)


def _http_json(path, method="GET", timeout=3.0):
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (CDP_PORT, path), method=method
    )
    with _opener_no_proxy().open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def cdp_ready():
    try:
        info = _http_json("/json/version", timeout=1.5)
        return bool(info.get("webSocketDebuggerUrl"))
    except Exception:
        return False


def ensure_edge(timeout=30.0):
    """Make sure our dedicated Edge instance is listening on CDP_PORT."""
    if cdp_ready():
        return True
    if not os.path.exists(EDGE_PATH):
        log("edge executable not found: %s" % EDGE_PATH)
        return False
    os.makedirs(PROFILE_DIR, exist_ok=True)
    args = [
        EDGE_PATH,
        "--remote-debugging-port=%d" % CDP_PORT,
        "--remote-allow-origins=*",
        "--user-data-dir=" + PROFILE_DIR,
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=msEdgeFirstRunExperience,CalculateNativeWinOcclusion",
        "--no-proxy-server",
        "--disable-background-networking",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-backgrounding-occluded-windows",
        "--disable-sync",
        "--disable-extensions",
        "--window-position=-32000,-32000",
        "--window-size=1280,860",
        "--new-window",
        "about:blank",
    ]
    creationflags = 0
    if os.name == "nt":
        creationflags = (
            getattr(subprocess, "DETACHED_PROCESS", 0x8)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
        )
    try:
        subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            creationflags=creationflags,
        )
    except Exception as exc:
        log("failed to start edge: %s" % exc)
        return False
    end = time.time() + timeout
    while time.time() < end:
        time.sleep(0.5)
        if cdp_ready():
            time.sleep(1.0)
            return True
    log("edge CDP did not come up within %.0fs" % timeout)
    return False


def get_page():
    tabs = _http_json("/json/list")
    pages = [
        t for t in tabs if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
    ]
    for tab in pages:
        if "172.19.7.17" in (tab.get("url") or ""):
            return tab
    if pages:
        return pages[0]
    try:
        return _http_json("/json/new?about:blank", method="PUT")
    except Exception:
        return _http_json("/json/new", method="PUT")


def connect_page():
    if not ensure_edge():
        raise CDPError("edge CDP unavailable")
    # Always use a fresh tab: after a page reload/navigation, CDP real mouse
    # events into an existing (offscreen) tab can silently stop reaching the
    # page. A brand-new tab + navigate behaves like a real user opening the
    # portal and receives mouse clicks reliably.
    try:
        tab = _http_json("/json/new?about:blank", method="PUT")
    except Exception:
        tab = get_page()
    try:
        new_id = tab.get("id")
        for t in _http_json("/json/list"):
            if t.get("type") == "page" and t.get("id") and t.get("id") != new_id:
                try:
                    _http_json("/json/close/" + t["id"], timeout=2.0)
                except Exception:
                    pass
    except Exception:
        pass
    c = CDP(tab["webSocketDebuggerUrl"])

    def on_dialog(params):
        msg = params.get("message", "")
        log("JS dialog opened, auto-accepting (len=%d)" % len(msg))
        try:
            c.send_raw("Page.handleJavaScriptDialog", {"accept": True})
        except Exception:
            pass

    c.on("Page.javascriptDialogOpening", on_dialog)
    c.call("Page.enable")
    c.call("Runtime.enable")
    try:
        c.call("Page.bringToFront")
    except Exception:
        pass
    try:
        c.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": 1280,
                "height": 860,
                "deviceScaleFactor": 1,
                "mobile": False,
            },
        )
    except Exception:
        pass
    return c


def eval_js(c, expression):
    try:
        res = c.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": False},
        )
    except Exception:
        return None
    if "exceptionDetails" in res:
        return None
    return res.get("result", {}).get("value")


def navigate(c, url, timeout=20.0):
    c.call("Page.navigate", {"url": url})
    time.sleep(0.8)
    end = time.time() + timeout
    stable = 0
    last = {"title": "", "url": url, "rs": ""}
    while time.time() < end:
        c.pump(0.35)
        raw = eval_js(
            c,
            "JSON.stringify({rs:document.readyState,title:document.title,url:location.href})",
        )
        try:
            cur = json.loads(raw or "{}")
        except Exception:
            cur = {}
        if cur:
            last = cur
        if cur.get("rs") == "complete" and cur.get("title"):
            stable += 1
            if stable >= 2:
                time.sleep(0.8)
                c.pump(0.3)
                break
        else:
            stable = 0
        time.sleep(0.4)
    try:
        c.call("Page.bringToFront")
    except Exception:
        pass
    time.sleep(0.5)
    return last


def page_state(c):
    raw = eval_js(
        c,
        """JSON.stringify((function(){
            function vis(e){
                if(!e)return false;
                var r=e.getBoundingClientRect();
                var s=getComputedStyle(e);
                return r.width>0 && r.height>0 && s.display!='none' && s.visibility!='hidden';
            }
            var logoutEls=Array.from(document.querySelectorAll('input[name=logout],a[onclick*="wc("],button[name=logout]'));
            var ddddd=document.querySelector('input[name=DDDDD]');
            var upass=document.querySelector('input[name=upass]');
            var agree=document.querySelector('input[name=C1]');
            var captcha=document.querySelector('input[name=captcha]');
            return {
                title: document.title || '',
                url: location.href || '',
                hasLogout: logoutEls.some(vis),
                hasLogin: Array.from(document.querySelectorAll('input[name=DDDDD],input[name=upass]')).some(vis),
                hasAgreement: !!agree,
                hasCaptcha: vis(captcha)
            };
        })())""",
    )
    try:
        d = json.loads(raw or "{}")
    except Exception:
        d = {}
    d.setdefault("title", "")
    d.setdefault("url", "")
    d.setdefault("hasLogout", False)
    d.setdefault("hasLogin", False)
    d.setdefault("hasAgreement", False)
    d.setdefault("hasCaptcha", False)
    return d


_RECT_JS = """(function(){
    var el = (%s);
    if (!el) return null;
    try { el.scrollIntoView({block:'center', inline:'center'}); } catch(e) {}
    var r = el.getBoundingClientRect();
    var cs = window.getComputedStyle(el);
    if (!r || r.width <= 0 || r.height <= 0) return null;
    if (cs.display == 'none' || cs.visibility == 'hidden' || parseFloat(cs.opacity || '1') == 0) return null;
    return {x: r.left + r.width/2, y: r.top + r.height/2, width: r.width, height: r.height};
})()"""


def find_rect(c, element_js):
    val = eval_js(c, _RECT_JS % element_js)
    return val if isinstance(val, dict) else None


def click_rect(c, rect):
    x = float(rect["x"])
    y = float(rect["y"])
    c.call(
        "Input.dispatchMouseEvent",
        {"type": "mouseMoved", "x": x, "y": y, "button": "none"},
    )
    c.call(
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
    )
    c.call(
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
    )


def click_element(c, element_js, label):
    rect = find_rect(c, element_js)
    if not rect:
        log("element not found/not visible: %s" % label)
        return False
    click_rect(c, rect)
    log("clicked %s at (%d,%d)" % (label, int(rect["x"]), int(rect["y"])))
    return True


_SET_INPUT_JS = """(function(){
    var el = (%s);
    if (!el) return false;
    try { el.focus(); } catch(e) {}
    try {
        var desc = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value');
        if (desc && desc.set) { desc.set.call(el, %s); } else { el.value = %s; }
    } catch(e) { el.value = %s; }
    el.dispatchEvent(new Event('input', {bubbles:true}));
    el.dispatchEvent(new Event('change', {bubbles:true}));
    return true;
})()"""


def set_input(c, element_js, value):
    lit = json.dumps(value)
    raw = eval_js(c, _SET_INPUT_JS % (element_js, lit, lit, lit))
    return bool(raw)


def capture(c, name):
    os.makedirs(EVIDENCE_DIR, exist_ok=True)
    path = os.path.join(EVIDENCE_DIR, name)
    try:
        res = c.call("Page.captureScreenshot", {"format": "png"}, timeout=15)
        with open(path, "wb") as f:
            f.write(base64.b64decode(res.get("data", "")))
        log("screenshot saved: %s" % path)
    except Exception as exc:
        log("screenshot failed: %s" % exc)
    return path


def dump_html(c, name):
    os.makedirs(EVIDENCE_DIR, exist_ok=True)
    path = os.path.join(EVIDENCE_DIR, name)
    html = eval_js(c, "document.documentElement ? document.documentElement.outerHTML : ''")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(html or "")
        log("html dumped: %s (len=%d)" % (path, len(html or "")))
    except Exception as exc:
        log("html dump failed: %s" % exc)
    return path


def dump_dom_summary(c, log_cb=None):
    """Log concise ASCII summary of visible form controls (no Chinese text)."""
    raw = eval_js(
        c,
        """JSON.stringify(Array.from(document.querySelectorAll('input,select,button,a')).map(function(e){
            var r=e.getBoundingClientRect();
            return {tag:e.tagName,name:e.getAttribute('name')||'',type:e.getAttribute('type')||'',
                    value:(e.getAttribute('value')||'').slice(0,30),
                    visible:(r.width>0&&r.height>0)};
        }).filter(function(x){return x.visible;}))""",
    )
    try:
        items = json.loads(raw or "[]")
    except Exception:
        items = []
    parts = []
    for it in items[:25]:
        val = redact(it.get("value", "")).encode("ascii", "replace").decode()
        parts.append(
            "%s[name=%s,type=%s,val=%s]"
            % (it.get("tag"), it.get("name"), it.get("type"), val)
        )
    line = "visible controls: " + ", ".join(parts)
    (log_cb or log)(line)