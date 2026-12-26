#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Campus network watchdog v3 for CQJTU Dr.COM portal (WS-20260426DSJW).

Strategy:
  1. Only real internet reachability (https://www.baidu.com, via ProxyHandler({}))
     counts as ONLINE. Portal pages / JSONP result=1 are NOT trusted.
  2. When offline:
       a) resolve physical adapters by network_mode (auto=wired first / wired /
          wifi); never force Wi-Fi when wired Ethernet is usable; check Wi-Fi
          Software/Hardware radio before netsh wlan connect;
       b) query /drcom/chkstatus for real portal state, IP, account, flow, time;
       c) only if portal says online while baidu is unreachable (fake/stale
          session), run browser-UI logout first; otherwise login directly;
       d) primary recovery = browser-UI login (portal_login_ui.py): real Edge
          page + real mouse click, dynamically extracted AC candidates;
       e) if direct login fails and portal then says online (fake session),
          run browser-UI logout then browser-UI login once.

Usage:
    pythonw.exe watchdog.py            # run forever (daemon loop)
    python.exe  watchdog.py --once     # single check / recovery attempt
    python.exe  watchdog.py --install  # install logon scheduled task and start
    python.exe  watchdog.py --uninstall
"""

import argparse
import contextlib
import ctypes
import datetime
import importlib
import io
import os
import subprocess
import sys
import threading
import time

# ------------------------- configuration -------------------------
PORTAL_HOST = "172.19.7.17"

CHECK_INTERVAL = 10          # seconds between checks while online
OFFLINE_RESCUE_DELAY = 60    # seconds offline before rescue
LOGIN_RETRY_GAP = 60         # seconds between recovery attempts

NO_WINDOW = 0x08000000 if os.name == "nt" else 0

SOURCE_DIR = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = SOURCE_DIR
RESOURCE_DIR = getattr(sys, "_MEIPASS", SOURCE_DIR)
LOG_FILE = os.environ.get("CAMPUS_CLICK_LOG", config_store.CLICK_LOG_PATH)
LOCK_NAME = "CampusNetClick_CQJTU_v1"
TASK_NAME = "CampusNetClick"
SCRIPT_GATE = os.environ.get("CAMPUS_SCRIPT_GATE", config_store.GATE_PATH)
SCRIPT_GATE_TTL = float(os.environ.get("CAMPUS_SCRIPT_GATE_TTL", "35"))

if not getattr(sys, "frozen", False):
    # Never put the EXE's folder on sys.path in a frozen build: stray .py files
    # next to the EXE could shadow the modules bundled inside the EXE.
    if SOURCE_DIR not in sys.path:
        sys.path.insert(0, SOURCE_DIR)

from portal_ui import check_online, ensure_edge  # noqa: E402
import config_store  # noqa: E402
import network_utils as net  # noqa: E402


def script_gate_remaining():
    """Seconds left on the script-watchdog recovery gate, 0 if absent/expired."""
    try:
        age = time.time() - os.path.getmtime(SCRIPT_GATE)
    except OSError:
        return 0.0
    return max(0.0, SCRIPT_GATE_TTL - age)


def _pick_console_python():
    exe = sys.executable
    cand = os.path.join(os.path.dirname(exe), "python.exe")
    if os.path.exists(cand):
        return cand
    return exe


PYTHON_EXE = _pick_console_python()


# ------------------------- logging -------------------------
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
        line = "%s [%s] %s" % (ts, level, msg)
        try:
            print(line, flush=True)
        except Exception:
            pass
        try:
            with open(self.path, "a", encoding="utf-8", errors="replace") as f:
                f.write(line + "\n")
        except Exception:
            pass


LOG = Logger(LOG_FILE)

_status_lock = threading.Lock()
_status_text = "starting"
_recovery_lock = threading.Lock()


def set_status(text):
    global _status_text
    with _status_lock:
        _status_text = str(text)


def get_status():
    with _status_lock:
        return _status_text


def info(msg):
    LOG.log("INFO", msg)


def warn(msg):
    LOG.log("WARN", msg)


def error(msg):
    LOG.log("ERROR", msg)


# ------------------------- network helpers -------------------------
def _decode(data):
    for enc in ("mbcs", "utf-8", "gbk"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode("utf-8", "replace")


def prepare_network(settings=None):
    if settings is None:
        settings = config_store.load_settings()
    return net.prepare_network(settings, logger_info=info, logger_warn=warn)


def wlan_state(settings=None):
    """Return (connected_to_target, current_ssid); bilingual parser in network_utils."""
    if settings is None:
        settings = config_store.load_settings()
    ssid = config_store.normalize_ssid(settings.get("ssid"))
    st = net.query_wlan_interfaces()
    iface = net.select_wlan_interface(st.get("interfaces") or [], ssid)
    if not iface:
        return False, ""
    connected = bool(iface.get("connected") and iface.get("ssid", "").lower() == ssid.lower())
    return connected, iface.get("ssid", "")


def ensure_wlan(settings=None):
    """Backward-compatible wrapper; radio Off is skipped without netsh connect/wait."""
    if settings is None:
        settings = config_store.load_settings()
    return net.ensure_wlan_connected(settings, logger_info=info, logger_warn=warn)


def _is_wlan_ready(settings=None):
    connected, _ssid = wlan_state(settings)
    return connected


def get_local_ip(settings=None):
    if os.name != "nt":
        return ""
    if settings is None:
        settings = config_store.load_settings()
    return net.resolve_network(settings).get("ip") or ""


# ------------------------- UI script runner -------------------------
def run_ui_script(script_name, timeout=100):
    """Run one of the browser-simulation scripts; relay its output to the log."""
    script = os.path.join(BASE_DIR, script_name)
    if not os.path.exists(script) and not getattr(sys, "frozen", False):
        error("UI script missing: %s" % script)
        return False
    if getattr(sys, "frozen", False):
        mod_name = os.path.splitext(script_name)[0]
        info("run UI script: %s (timeout=%ss)" % (script_name, timeout))
        start = time.time()
        buf = io.StringIO()
        rc = 1
        try:
            mod = importlib.import_module(mod_name)
            with contextlib.redirect_stdout(buf):
                rc = mod.main()
            if rc is None:
                rc = 0
        except SystemExit as exc:
            rc = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        except Exception as exc:
            error("run %s failed: %r" % (script_name, exc))
            rc = 1
        for line in buf.getvalue().splitlines()[-50:]:
            if line.strip():
                info("[%s] %s" % (script_name, line.strip()))
        info(
            "%s finished exit=%s elapsed=%.1fs"
            % (script_name, rc, time.time() - start)
        )
        return rc == 0
    cmd = [PYTHON_EXE, script]
    info("run UI script: %s (timeout=%ss)" % (script_name, timeout))
    start = time.time()
    try:
        p = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            creationflags=NO_WINDOW,
        )
        out = _decode(p.stdout or b"")
        err = _decode(p.stderr or b"")
        for line in out.splitlines()[-50:]:
            if line.strip():
                info("[%s] %s" % (script_name, line.strip()))
        for line in err.splitlines()[-20:]:
            if line.strip():
                warn("[%s:err] %s" % (script_name, line.strip()))
        info(
            "%s finished exit=%s elapsed=%.1fs"
            % (script_name, p.returncode, time.time() - start)
        )
        return p.returncode == 0
    except subprocess.TimeoutExpired as exc:
        warn("%s TIMEOUT after %ss" % (script_name, timeout))
        raw = exc.stdout or b""
        try:
            out = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        except Exception:
            out = ""
        for line in out.splitlines()[-25:]:
            if line.strip():
                info("[%s] %s" % (script_name, line.strip()))
        return False
    except Exception as exc:
        error("run %s failed: %r" % (script_name, exc))
        return False


# ------------------------- single instance lock -------------------------
def acquire_single_instance():
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, LOCK_NAME)
        last_err = kernel32.GetLastError()
        if last_err == 183:  # ERROR_ALREADY_EXISTS
            return None
        return handle
    except Exception:
        return True


# ------------------------- recovery logic -------------------------
def query_portal_status():
    """GET /drcom/chkstatus via ProxyHandler({}) and log real portal state."""
    portal = net.query_chkstatus(timeout=4.0)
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
            % (portal.get("http_status"), _decode(str(portal.get("error") or "-"))[:120])
        )
    return portal


def primary_ui_login(elapsed):
    """Direct browser-UI login attempt (no logout); true only if baidu really reachable."""
    info("offline %ds: direct browser-UI login attempt" % int(elapsed))
    run_ui_script("portal_login_ui.py", timeout=180)
    return check_online(timeout=5.0)


def recover_browser(elapsed):
    """Conditional logout/relogin strategy shared by manual and automatic recovery.

    1. Resolve physical network (wired first in auto; never force Wi-Fi; skip
       netsh wlan connect when radio is Software/Hardware Off).
    2. Query /drcom/chkstatus.
    3. Only fake-online (portal online, baidu unreachable) triggers browser
       logout first; otherwise try direct browser login.
    4. If direct login leaves portal online while baidu still fails, logout
       once and login again (session-conflict recovery).
    """
    with _recovery_lock:
        settings = config_store.load_settings()
        if not config_store.is_configured(settings):
            set_status("unconfigured")
            warn("browser recovery skipped: account/password not configured")
            return False
        set_status("recovering: checking network")
        info(
            "offline %ds: browser-UI recovery start (mode=%s ssid=%s isp=%s)"
            % (int(elapsed), settings.get("network_mode"), settings.get("ssid"), settings.get("isp"))
        )
        ctx = prepare_network(settings)
        info(
            "network resolved: mode=%s link=%s ip=%s adapter=%s"
            % (ctx.get("mode"), ctx.get("link"), ctx.get("ip") or "-", ctx.get("adapter") or "-")
        )
        if check_online(timeout=5.0):
            set_status("online")
            info("already online after network preparation: baidu reachable")
            return True

        portal = query_portal_status()
        fake_online = bool(portal.get("parsed") and portal.get("online"))
        ok_ui = False
        if fake_online:
            set_status("recovering: logout -> login")
            info("portal reports ONLINE but baidu unreachable -> browser logout first, then login")
            run_ui_script("portal_logout_ui.py", timeout=60)
            time.sleep(1.5)
            ok_ui = run_ui_script("portal_login_ui.py", timeout=180)
        else:
            set_status("recovering: direct login")
            info("portal reports OFFLINE/unknown -> direct browser login without logout")
            ok_ui = run_ui_script("portal_login_ui.py", timeout=180)
            ok = check_online(timeout=5.0)
            if not ok:
                portal2 = query_portal_status()
                if portal2.get("parsed") and portal2.get("online"):
                    info("direct login left portal ONLINE while baidu unreachable -> logout once, then login again")
                    run_ui_script("portal_logout_ui.py", timeout=60)
                    time.sleep(1.5)
                    ok_ui = run_ui_script("portal_login_ui.py", timeout=180)

        ok = check_online(timeout=5.0)
        set_status("online" if ok else "offline (recovery failed)")
        info(
            "browser-UI recovery result: baidu_reachable=%s ui_exit_ok=%s"
            % (ok, bool(ok_ui))
        )
        return ok


def rescue_logout_then_login(elapsed):
    """Backward-compatible alias for the conditional recovery strategy."""
    return recover_browser(elapsed)


def manual_recovery():
    """Triggered from the tray menu: run one conditional browser recovery."""
    info("manual recovery requested from tray icon")
    settings = config_store.load_settings()
    if not config_store.is_configured(settings):
        set_status("unconfigured")
        warn("manual recovery skipped: account/password not configured")
        return False
    ok = recover_browser(0)
    if ok:
        info("manual recovery succeeded: baidu reachable")
    else:
        warn("manual recovery failed: baidu still unreachable")
    return ok


def run_once():
    info("single check mode (v3)")
    settings = config_store.load_settings()
    if not config_store.is_configured(settings):
        error("account/password not configured; set them from the tray menu first")
        return 1
    ctx = net.resolve_network(settings)
    online = check_online(timeout=5.0)  # never gated by WLAN state
    info(
        "check: mode=%s link=%s ip=%s online=%s"
        % (ctx.get("mode"), ctx.get("link"), ctx.get("ip") or "-", online)
    )
    if online:
        return 0
    if recover_browser(0):
        info("network RECOVERED by browser-UI recovery")
        return 0
    error("single check mode: recovery failed")
    return 1


def run_daemon(stop_event=None, mutex_handle=None):
    mutex = mutex_handle if mutex_handle is not None else acquire_single_instance()
    if mutex is None:
        info("another watchdog instance is already running; exiting")
        return 0
    info(
        "watchdog v3 started (interval=%ss, rescue_delay=%ss, task=%s)"
        % (CHECK_INTERVAL, OFFLINE_RESCUE_DELAY, TASK_NAME)
    )

    def _wait(seconds):
        if stop_event is not None:
            return stop_event.wait(seconds)
        time.sleep(seconds)
        return False

    if not config_store.is_configured():
        info("account/password not configured; waiting for settings before launching Edge")
        set_status("unconfigured")
        while not config_store.is_configured():
            if _wait(2):
                set_status("stopped")
                info("watchdog stopped")
                return 0

    try:
        set_status("starting Edge")
        ready = ensure_edge(30.0)
        info("edge CDP ready at startup: %s" % ready)
    except Exception as exc:
        warn("ensure_edge at startup failed: %r" % (exc,))

    last_state = None
    offline_since = None
    last_login_try = 0.0
    last_rescue = 0.0
    last_heartbeat = 0.0
    gate_standby_logged = False

    while not (stop_event is not None and stop_event.is_set()):
        try:
            if not config_store.is_configured():
                if last_state != "unconfigured":
                    info("account/password not configured; waiting for settings")
                    set_status("unconfigured")
                    last_state = "unconfigured"
                    last_login_try = 0.0
                if _wait(2):
                    break
                continue
            now = time.time()
            settings = config_store.load_settings()
            ctx = net.resolve_network(settings)
            mode = ctx.get("mode")
            link = ctx.get("link")
            ip = ctx.get("ip") or "-"
            online = check_online(timeout=5.0)  # never gated by WLAN state

            if online:
                if last_state is not True:
                    if offline_since:
                        info(
                            "network ONLINE after %.0fs offline (mode=%s link=%s ip=%s)"
                            % (now - offline_since, mode, link, ip)
                        )
                    else:
                        info("network ONLINE (mode=%s link=%s ip=%s)" % (mode, link, ip))
                last_state = True
                offline_since = None
                last_login_try = 0.0
                last_rescue = 0.0
                gate_standby_logged = False
                set_status("online")
                if now - last_heartbeat >= 300:
                    info("heartbeat: ONLINE mode=%s link=%s ip=%s" % (mode, link, ip))
                    last_heartbeat = now
                if _wait(CHECK_INTERVAL):
                    break
                continue

            if last_state is not False:
                # Only an online -> offline transition with a usable physical
                # link still present is an operator-side disconnect.  Physical
                # link loss (user unplugged/turned off Wi-Fi), explicit logout
                # and app exit are never recorded.
                if last_state is True:
                    link_name = ctx.get("link") or "none"
                    ip_addr = ctx.get("ip") or ""
                    if (
                        link_name in ("wired", "wifi")
                        and ip_addr
                        and not config_store.manual_disconnect_recent()
                    ):
                        if config_store.record_operator_disconnect(link_name, ip_addr):
                            info(
                                "operator disconnect event recorded: link=%s ip=%s"
                                % (link_name, ip_addr)
                            )
                        elif not config_store.disconnect_logging_enabled():
                            info(
                                "operator disconnect detected but logging is disabled: link=%s ip=%s"
                                % (link_name, ip_addr)
                            )
                    elif config_store.manual_disconnect_recent():
                        info("offline after explicit user logout; not recorded as operator disconnect")
                    else:
                        info(
                            "offline without usable physical link; not recorded as operator disconnect "
                            "(link=%s ip=%s)" % (link_name, ip_addr or "-")
                        )
                warn("network OFFLINE detected (mode=%s link=%s ip=%s)" % (mode, link, ip))
                set_status("offline - checking")
            last_state = False
            if offline_since is None:
                offline_since = now
            elapsed = now - offline_since

            # Let the lightweight script watchdog try first while its gate is
            # fresh. If the script fails, the gate expires and we take over.
            gate_left = script_gate_remaining()
            if gate_left > 0:
                if not gate_standby_logged:
                    info(
                        "script recovery gate active (%.0fs left): rough browser fallback standing by"
                        % gate_left
                    )
                    gate_standby_logged = True
                set_status("offline - script recovering")
                if _wait(2):
                    break
                continue
            if gate_standby_logged:
                info("script recovery gate expired: rough browser fallback taking over")
                gate_standby_logged = False

            # Conditional browser-UI recovery: chkstatus first; logout only
            # for fake-online/session-conflict; otherwise direct login.
            if last_login_try == 0.0 or (now - last_login_try) >= LOGIN_RETRY_GAP:
                last_login_try = now
                if recover_browser(elapsed):
                    info(
                        "network RECOVERED by browser-UI recovery (offline=%.0fs)"
                        % (time.time() - offline_since)
                    )
                    last_state = True
                    offline_since = None
                    last_login_try = 0.0
                    last_rescue = 0.0
                    set_status("online")
                    continue
                warn(
                    "browser-UI recovery did not restore network; next attempt in %ds"
                    % LOGIN_RETRY_GAP
                )
            if _wait(5):
                break

        except KeyboardInterrupt:
            info("watchdog stopped (KeyboardInterrupt)")
            set_status("stopped")
            return 0
        except Exception as exc:
            error("unexpected error: %r" % (exc,))
            if _wait(5):
                break

    set_status("stopped")
    info("watchdog stopped")
    return 0


# ------------------------- scheduled task -------------------------
def install_task():
    if getattr(sys, "frozen", False):
        exe = sys.executable
        script = ""
        arg = ""
    else:
        exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if not os.path.exists(exe):
            exe = sys.executable
        script = os.path.abspath(__file__)
        arg = '"%s"' % script
    user = "%s\\%s" % (os.environ.get("COMPUTERNAME", ""), os.environ.get("USERNAME", ""))
    ps = (
        "$ErrorActionPreference='Stop';"
        "Stop-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue;"
        "Unregister-ScheduledTask -TaskName '%s' -Confirm:$false -ErrorAction SilentlyContinue;"
        "$a=New-ScheduledTaskAction -Execute '%s' -Argument '%s';"
        "$t=New-ScheduledTaskTrigger -AtLogOn -User '%s';"
        "$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) "
        "-MultipleInstances IgnoreNew;"
        "$p=New-ScheduledTaskPrincipal -UserId '%s' -LogonType Interactive -RunLevel Limited;"
        "Register-ScheduledTask -TaskName '%s' -Action $a -Trigger $t -Settings $s -Principal $p -Force | Out-Null;"
        "Start-ScheduledTask -TaskName '%s';"
        "Start-Sleep -Seconds 3;"
        "Get-ScheduledTask -TaskName '%s' | Select-Object TaskName,State | Format-List"
    ) % (TASK_NAME, TASK_NAME, exe, arg, user, user, TASK_NAME, TASK_NAME, TASK_NAME)
    print("[install] executable:", exe)
    print("[install] script    :", script or "(frozen exe, no script)")
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    print(_decode(r.stdout or b"").strip())
    if r.returncode != 0:
        print("[install] stderr:", _decode(r.stderr or b"").strip())
        return r.returncode
    return 0


def uninstall_task():
    ps = (
        "Stop-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue;"
        "Unregister-ScheduledTask -TaskName '%s' -Confirm:$false -ErrorAction SilentlyContinue;"
        "Write-Output 'task removed'"
    ) % (TASK_NAME, TASK_NAME)
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    print(_decode(r.stdout or b"").strip())
    return r.returncode


def main():
    global CHECK_INTERVAL
    if os.name == "nt":
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="single check/recovery then exit")
    ap.add_argument("--interval", type=int, default=CHECK_INTERVAL, help="online check interval")
    ap.add_argument("--install", action="store_true", help="install logon task and start")
    ap.add_argument("--uninstall", action="store_true", help="remove scheduled task")
    args = ap.parse_args()
    CHECK_INTERVAL = max(5, args.interval)
    if args.install:
        sys.exit(install_task())
    if args.uninstall:
        sys.exit(uninstall_task())
    if args.once:
        sys.exit(run_once())
    sys.exit(run_daemon())


if __name__ == "__main__":
    main()