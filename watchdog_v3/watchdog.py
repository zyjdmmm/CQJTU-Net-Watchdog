#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Campus network watchdog v3 for CQJTU Dr.COM portal (WS-20260426DSJW).

Strategy (per user's design):
  1. Only real internet reachability (https://www.baidu.com) counts as ONLINE.
     Portal pages / JSONP result=1 are NOT trusted.
  2. When offline:
       a) ensure Wi-Fi (WLAN) is associated to cqjtu-wlan;
       b) primary recovery = browser-UI login (portal_login_ui.py): real Edge
          page + real mouse click on the login button, which uses the correct
          portal endpoint (port 801 /eportal/portal/login).
       c) if still offline after 60s (primary failed) -> RESCUE: browser-UI
          logout (portal_logout_ui.py, click logout + confirm) then browser-UI
          login again. This self-heals a "fake online" / half-authenticated
          state where portal shows online but baidu is unreachable.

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
import re
import socket
import subprocess
import sys
import threading
import time

# ------------------------- configuration -------------------------
PORTAL_HOST = "172.19.7.17"
WLAN_INTERFACE = "WLAN"
WLAN_SSID = "cqjtu-wlan"
WLAN_PROFILE = "cqjtu-wlan"
WLAN_CONNECT_TIMEOUT = 25

CHECK_INTERVAL = 10          # seconds between checks while online
OFFLINE_RESCUE_DELAY = 60    # seconds offline before rescue logout->login
LOGIN_RETRY_GAP = 60         # seconds between recovery attempts

NO_WINDOW = 0x08000000 if os.name == "nt" else 0

SOURCE_DIR = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = SOURCE_DIR
RESOURCE_DIR = getattr(sys, "_MEIPASS", SOURCE_DIR)
LOG_FILE = os.path.join(BASE_DIR, "watchdog.log")
LOCK_NAME = "CampusNetClick_CQJTU_v1"
TASK_NAME = "CampusNetClick"
SCRIPT_GATE = os.path.join(BASE_DIR, "script_recovery.gate")
SCRIPT_GATE_TTL = float(os.environ.get("CAMPUS_SCRIPT_GATE_TTL", "35"))

if not getattr(sys, "frozen", False):
    # Never put the EXE's folder on sys.path in a frozen build: stray .py files
    # next to the EXE could shadow the modules bundled inside the EXE.
    if SOURCE_DIR not in sys.path:
        sys.path.insert(0, SOURCE_DIR)

from portal_ui import check_online, ensure_edge  # noqa: E402
import config_store  # noqa: E402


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


def get_wlan_ip():
    ps = (
        "(Get-NetIPAddress -InterfaceAlias '%s' -AddressFamily IPv4 -ErrorAction SilentlyContinue "
        "| Where-Object {$_.IPAddress -notlike '169.254.*'} | Select-Object -First 1).IPAddress"
        % WLAN_INTERFACE
    )
    rc, out = _run(["powershell", "-NoProfile", "-Command", ps], timeout=12)
    if rc == 0:
        for line in out.splitlines():
            ip = line.strip()
            if (
                re.match(r"^\d{1,3}(\.\d{1,3}){3}$", ip)
                and not ip.startswith("169.254.")
                and ip != "127.0.0.1"
            ):
                return ip
    return ""


def ensure_wlan():
    """Associate to campus Wi-Fi if it was dropped; returns (ok, detail)."""
    connected, ssid = wlan_state()
    if connected and ssid.lower() == WLAN_SSID.lower():
        ip = get_wlan_ip()
        if ip:
            return True, "connected ssid=%s ip=%s" % (ssid, ip)
    if connected:
        info("wlan connected to wrong ssid=%r; disconnecting" % ssid)
        _run(["netsh", "wlan", "disconnect", "interface=%s" % WLAN_INTERFACE], timeout=8)
    info(
        "wlan not ready (connected=%s ssid=%r); connecting profile '%s'"
        % (connected, ssid, WLAN_PROFILE)
    )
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
            ip = get_wlan_ip()
            if ip:
                info("wlan connected: ssid=%s ip=%s" % (ssid, ip))
                return True, "connected ssid=%s ip=%s" % (ssid, ip)
    connected, ssid = wlan_state()
    return False, "timeout waiting for wlan (connected=%s ssid=%r)" % (connected, ssid)


def _is_wlan_ready():
    connected, ssid = wlan_state()
    return bool(connected and ssid.lower() == WLAN_SSID.lower())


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
def primary_ui_login(elapsed):
    """Browser-UI login attempt; returns True only if baidu is really reachable."""
    info("offline %ds: PRIMARY browser-UI login attempt" % int(elapsed))
    ok = run_ui_script("portal_login_ui.py", timeout=140)
    if ok:
        info("browser-UI login reported success")
    elif check_online(timeout=5.0):
        info("browser-UI login failed but baidu is reachable")
    else:
        warn("browser-UI login did not restore internet")
    return check_online(timeout=5.0)


def rescue_logout_then_login(elapsed):
    """Every recovery attempt: browser-UI logout (handles fake-online pages),
    then browser-UI login. Same order as the user's manual reconnect."""
    with _recovery_lock:
        set_status("recovering: logout -> login")
        info(
            "offline %ds: browser-UI recovery: logout -> login"
            % int(elapsed)
        )
        run_ui_script("portal_logout_ui.py", timeout=60)
        time.sleep(2)
        info("recovery step 2: browser-UI login")
        run_ui_script("portal_login_ui.py", timeout=140)
        ok = check_online(timeout=5.0)
        set_status("online" if ok else "offline (recovery failed)")
        return ok


def manual_recovery():
    """Triggered from the tray menu: run one logout -> login recovery."""
    info("manual recovery requested from tray icon")
    if not config_store.is_configured():
        set_status("unconfigured")
        warn("manual recovery skipped: account/password not configured")
        return False
    ok = rescue_logout_then_login(0)
    if ok:
        info("manual recovery succeeded: baidu reachable")
    else:
        warn("manual recovery failed: baidu still unreachable")
    return ok


def run_once():
    info("single check mode (v3)")
    if not config_store.is_configured():
        error("account/password not configured; set them from the tray menu first")
        return 1
    wlan_ok = _is_wlan_ready()
    online = check_online(timeout=5.0) if wlan_ok else False
    info("check: wlan_ok=%s online=%s" % (wlan_ok, online))
    if online:
        return 0
    if not wlan_ok:
        ok_w, detail = ensure_wlan()
        info("ensure_wlan -> ok=%s detail=%s" % (ok_w, detail))
        if check_online(timeout=5.0):
            info("network RECOVERED after WLAN reconnect")
            return 0
    if rescue_logout_then_login(0):
        info("network RECOVERED by browser-UI logout->login")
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
            wlan_ok = _is_wlan_ready()
            online = check_online(timeout=5.0) if wlan_ok else False

            if online:
                if last_state is not True:
                    if offline_since:
                        info("network ONLINE after %.0fs offline" % (now - offline_since))
                    else:
                        info("network ONLINE")
                last_state = True
                offline_since = None
                last_login_try = 0.0
                last_rescue = 0.0
                gate_standby_logged = False
                set_status("online")
                if now - last_heartbeat >= 300:
                    info("heartbeat: ONLINE wlan_ok=%s" % wlan_ok)
                    last_heartbeat = now
                if _wait(CHECK_INTERVAL):
                    break
                continue

            if last_state is not False:
                warn("network OFFLINE detected (wlan_ok=%s)" % wlan_ok)
                set_status("offline - checking")
            last_state = False
            if offline_since is None:
                offline_since = now
            elapsed = now - offline_since

            # Step 1: Wi-Fi association
            if not wlan_ok:
                set_status("offline - reconnecting Wi-Fi")
                ok_w, detail = ensure_wlan()
                info("ensure_wlan -> ok=%s detail=%s" % (ok_w, detail))
                if ok_w and check_online(timeout=5.0):
                    info("network RECOVERED after WLAN reconnect")
                    last_state = True
                    offline_since = None
                    last_login_try = 0.0
                    last_rescue = 0.0
                    set_status("online")
                    continue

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

            # Step 2: EVERY recovery attempt starts with browser-UI logout,
            # then browser-UI login (exactly like the manual reconnect flow:
            # click logout -> confirm -> fill account/password -> login).
            # This avoids trusting a "fake online" portal page or a ghost
            # session left behind by an earlier login attempt.
            if last_login_try == 0.0 or (now - last_login_try) >= LOGIN_RETRY_GAP:
                last_login_try = now
                if rescue_logout_then_login(elapsed):
                    info(
                        "network RECOVERED by browser-UI logout->login (offline=%.0fs)"
                        % (time.time() - offline_since)
                    )
                    last_state = True
                    offline_since = None
                    last_login_try = 0.0
                    last_rescue = 0.0
                    set_status("online")
                    continue
                warn(
                    "browser-UI logout->login did not restore network; next attempt in %ds"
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