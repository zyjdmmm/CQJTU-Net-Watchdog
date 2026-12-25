# -*- coding: utf-8 -*-
"""Modern browser-style settings & help panel for the Windows watchdog EXEs.

The panel is a tiny localhost web app (stdlib only) shown in an Edge app window
(--app=http://127.0.0.1:port/). It edits account/password/ISP, and documents
the critical portal AC parameters and recovery flow.
All console/log output is ASCII/English.
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import config_store

APP_NAME = "重庆交通大学网络看门狗"

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

_SERVER_LOCK = threading.Lock()
_SERVER = None
_PORT = None
_STATUS_PROVIDER = None
_LOG_FUNC = None
_PANEL_PROCS = []
_PROCS_LOCK = threading.Lock()


PAGE_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>重庆交通大学网络看门狗 · 设置与帮助</title>
<style>
:root {
  --bg: #f3f7fc;
  --card: #ffffff;
  --text: #172033;
  --muted: #667085;
  --line: #e4eaf2;
  --blue: #2563eb;
  --blue2: #0ea5a4;
  --green: #22c55e;
  --amber: #f59e0b;
  --red: #ef4444;
  --gray: #94a3b8;
  --shadow: 0 18px 50px rgba(37, 99, 235, .10);
}
* { box-sizing: border-box; }
html, body { height: 100%; }
body {
  margin: 0;
  color: var(--text);
  font-family: "Segoe UI Variable", "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", system-ui, -apple-system, sans-serif;
  background:
    radial-gradient(1000px 480px at 8% -10%, #dbeafe 0%, rgba(219,234,254,0) 60%),
    radial-gradient(900px 520px at 100% 0%, #ccfbf1 0%, rgba(204,251,241,0) 55%),
    linear-gradient(180deg, #f6f9fe 0%, #f1f6fb 100%);
  min-height: 100vh;
}
.wrap { max-width: 980px; margin: 0 auto; padding: 28px 22px 44px; }
.topbar {
  display: flex; align-items: center; gap: 16px; margin-bottom: 20px;
}
.logo {
  width: 48px; height: 48px; border-radius: 14px; flex: 0 0 auto;
  background: linear-gradient(135deg, #2563eb, #0ea5a4);
  box-shadow: 0 10px 24px rgba(37, 99, 235, .28);
  display: flex; align-items: center; justify-content: center;
}
.logo svg { width: 27px; height: 27px; }
.titlebox { flex: 1; min-width: 0; }
h1 { margin: 0; font-size: 22px; letter-spacing: .2px; font-weight: 700; }
.sub { margin-top: 4px; color: var(--muted); font-size: 13px; }
.status-pill {
  display: inline-flex; align-items: center; gap: 8px;
  padding: 8px 13px; border-radius: 999px; background: rgba(255,255,255,.82);
  border: 1px solid rgba(226,232,240,.95); box-shadow: 0 4px 14px rgba(15,23,42,.05);
  font-size: 12.5px; font-weight: 600; color: #334155; white-space: nowrap;
}
.dot { width: 9px; height: 9px; border-radius: 50%; background: var(--gray); display: inline-block; }
.dot.online { background: var(--green); box-shadow: 0 0 0 4px rgba(34,197,94,.14); }
.dot.recovering { background: var(--amber); box-shadow: 0 0 0 4px rgba(245,158,11,.16); }
.dot.offline { background: var(--red); box-shadow: 0 0 0 4px rgba(239,68,68,.14); }
.card {
  background: rgba(255,255,255,.94); border: 1px solid rgba(255,255,255,.9);
  border-radius: 20px; box-shadow: var(--shadow); overflow: hidden;
}
.tabs {
  display: flex; gap: 6px; padding: 10px 14px;
  border-bottom: 1px solid var(--line); background: rgba(248,250,252,.8);
}
.tab {
  appearance: none; border: 0; background: transparent; color: #475569;
  padding: 10px 18px; border-radius: 10px; font-size: 14px; font-weight: 600;
  cursor: pointer; transition: all .15s ease; font-family: inherit;
}
.tab:hover { background: #eef4ff; color: #1d4ed8; }
.tab.active { background: linear-gradient(135deg, #2563eb, #0e9f9a); color: #fff; box-shadow: 0 6px 16px rgba(37,99,235,.22); }
.pane { padding: 28px 30px 30px; }
.pane[hidden] { display: none; }
h2 { margin: 0 0 6px; font-size: 18px; }
.hint { margin: 0 0 22px; color: var(--muted); font-size: 13.5px; line-height: 1.7; }
.field { margin-bottom: 18px; }
label { display: block; font-size: 13px; font-weight: 650; margin-bottom: 8px; color: #334155; }
.input-wrap { position: relative; }
input[type="text"], input[type="password"], select {
  width: 100%; height: 48px; padding: 0 14px; border-radius: 12px;
  border: 1px solid #d7e0ec; background: #fbfdff; color: var(--text);
  font-size: 15px; font-family: inherit; outline: none; transition: border-color .15s, box-shadow .15s;
}
select { appearance: none; cursor: pointer; padding-right: 40px;
  background-image: linear-gradient(45deg, transparent 50%, #64748b 50%), linear-gradient(135deg, #64748b 50%, transparent 50%);
  background-position: calc(100% - 21px) 21px, calc(100% - 15px) 21px;
  background-size: 6px 6px, 6px 6px; background-repeat: no-repeat;
}
input[type="text"]:focus, input[type="password"]:focus, select:focus {
  border-color: #3b82f6; box-shadow: 0 0 0 4px rgba(59,130,246,.14); background-color: #fff;
}
input::placeholder { color: #a0aec0; }
.eye {
  position: absolute; right: 6px; top: 8px; width: 48px; height: 32px;
  border: 0; border-radius: 8px; background: transparent; color: #64748b;
  cursor: pointer; font-size: 12px; font-family: inherit; white-space: nowrap;
}
.eye:hover { background: #eef4ff; color: #1d4ed8; }
.form-row { display: flex; align-items: center; gap: 12px; margin-top: 22px; flex-wrap: wrap; }
.btn {
  appearance: none; border: 0; border-radius: 11px; padding: 11px 20px;
  font-size: 14px; font-weight: 650; font-family: inherit; cursor: pointer;
  background: linear-gradient(135deg, #2563eb, #0e9f9a); color: #fff;
  box-shadow: 0 8px 18px rgba(37,99,235,.20); transition: transform .08s, opacity .15s;
}
.btn:hover { opacity: .94; }
.btn:active { transform: translateY(1px); }
.btn:disabled { opacity: .55; cursor: default; }
.config-note { color: var(--muted); font-size: 12px; margin-top: 16px; line-height: 1.6; word-break: break-all; }
.code {
  font-family: "Cascadia Code", "SFMono-Regular", Consolas, monospace;
  background: #f1f5f9; color: #0f172a; padding: 2px 6px; border-radius: 6px;
  font-size: 12.5px; word-break: break-all;
}
.help-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.help-card {
  border: 1px solid #e5edf7; border-radius: 14px; padding: 16px 18px; background: #fbfdff;
}
.help-card h3 { margin: 0 0 8px; font-size: 14px; color: #1e3a8a; }
.help-card p { margin: 0; color: #475569; font-size: 13px; line-height: 1.7; }
.ac-card { grid-column: 1 / -1; background: linear-gradient(135deg, #eff6ff, #ecfdf5); border-color: #bfdbfe; }
.ac-params { display: flex; gap: 10px; flex-wrap: wrap; margin: 10px 0 6px; }
.param-pill {
  display: inline-flex; align-items: center; gap: 6px; padding: 7px 11px;
  border-radius: 9px; background: #fff; border: 1px solid #c7ddfb;
  font-family: "Cascadia Code", Consolas, monospace; font-size: 12.5px; color: #1d4ed8;
  box-shadow: 0 3px 8px rgba(37,99,235,.08);
}
.steps { margin: 8px 0 0; padding-left: 20px; color: #475569; font-size: 13px; line-height: 1.85; }
.steps li { margin-bottom: 3px; }
.toast {
  position: fixed; left: 50%; bottom: 26px; transform: translate(-50%, 20px);
  background: #0f172a; color: #fff; padding: 11px 18px; border-radius: 12px;
  font-size: 13px; box-shadow: 0 12px 30px rgba(15,23,42,.25);
  opacity: 0; pointer-events: none; transition: all .22s ease; z-index: 99;
}
.toast.show { opacity: 1; transform: translate(-50%, 0); }
.toast.error { background: #b91c1c; }
.footer { text-align: center; color: #94a3b8; font-size: 12px; margin-top: 16px; }
@media (max-width: 700px) {
  .wrap { padding: 18px 14px 30px; }
  .topbar { flex-wrap: wrap; }
  .status-pill { margin-left: 64px; }
  .pane { padding: 22px 18px 24px; }
  .help-grid { grid-template-columns: 1fr; }
}
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div class="logo" aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none"><path d="M12 3l7 3v5c0 4.6-3 8.3-7 10-4-1.7-7-5.4-7-10V6l7-3z" stroke="white" stroke-width="1.9" stroke-linejoin="round"/><path d="M8.6 12.1l2.2 2.2 4.5-4.7" stroke="white" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </div>
    <div class="titlebox">
      <h1>重庆交通大学网络看门狗</h1>
      <div class="sub">账号设置与使用帮助 · Windows 版托盘控制面板</div>
    </div>
    <div class="status-pill"><span id="statusDot" class="dot"></span><span id="statusText">状态读取中…</span></div>
  </div>

  <div class="card">
    <div class="tabs" role="tablist">
      <button id="tab-settings" class="tab active" type="button" onclick="showTab('settings')">账号设置</button>
      <button id="tab-help" class="tab" type="button" onclick="showTab('help')">使用帮助</button>
    </div>

    <section id="pane-settings" class="pane">
      <h2>账号设置</h2>
      <p class="hint">保存后立即生效。正式版和测试版放在同一目录时会共用这份配置；账号密码只保存在本机同目录的配置文件里，发布包不包含任何账号密码。</p>
      <form id="settingsForm" autocomplete="off">
        <div class="field">
          <label for="account">校园网账号</label>
          <div class="input-wrap">
            <input id="account" name="account" type="text" placeholder="请输入学号 / 上网账号" autocomplete="username" spellcheck="false">
          </div>
        </div>
        <div class="field">
          <label for="password">密码</label>
          <div class="input-wrap">
            <input id="password" name="password" type="password" placeholder="请输入上网密码" autocomplete="current-password">
            <button class="eye" type="button" id="togglePwd" onclick="togglePassword()">显示</button>
          </div>
        </div>
        <div class="field">
          <label for="isp">运营商</label>
          <select id="isp" name="isp">
            <option value="telecom">电信（@telecom）</option>
            <option value="cmcc">移动（@cmcc）</option>
            <option value="unicom">联通（@unicom）</option>
            <option value="campus">校园网（无后缀）</option>
          </select>
          <div class="hint" style="margin:8px 0 0;font-size:12px;">与学校门户登录页的运营商选项一致；保存后会写入本机配置，下次重连立即使用。</div>
        </div>
        <div class="form-row">
          <button id="saveBtn" class="btn" type="submit">保存设置</button>
          <span id="saveState" class="hint" style="margin:0;"></span>
        </div>
      </form>
      <div class="config-note">配置文件：<span id="configPath" class="code">读取中…</span></div>
    </section>

    <section id="pane-help" class="pane" hidden>
      <h2>使用帮助</h2>
      <p class="hint">只认一个标准：https://www.baidu.com 真正可达。断线或恢复时，托盘会弹出通知，图标也会变成醒目的大号标记。</p>
      <div class="help-grid">
        <div class="help-card ac-card">
          <h3>关键请求参数：AC 上下文（避免“假成功”）</h3>
          <p>登录请求必须带上当前 WLAN 的 AC 参数，否则门户可能返回成功，但实际没有建立有效会话，访问百度仍然失败。</p>
          <div class="ac-params">
            <span class="param-pill">wlan_ac_ip = 172.30.20.254</span>
            <span class="param-pill">wlan_ac_name = Ruijie_Ac_e7b008</span>
          </div>
          <p>登录接口 <span class="code">:801/eportal/portal/login</span>；注销接口 <span class="code">:801/eportal/portal/logout</span>。账号格式为 <span class="code">,0,账号@运营商后缀</span>：电信 <span class="code">@telecom</span>、移动 <span class="code">@cmcc</span>、联通 <span class="code">@unicom</span>、校园网（无后缀）。MAC 使用占位符 <span class="code">000000000000</span> 即可，无需注入或修改 MAC。</p>
        </div>
        <div class="help-card">
          <h3>状态图标与弹窗</h3>
          <p>绿色小圆点 = 在线；橙红色整圈大标记 = 已断开 / 正在恢复（已断开显示“!”，恢复中显示三个点）；灰色 = 启动中或未配置账号。断线和恢复都会在右下角弹出系统通知。</p>
        </div>
        <div class="help-card">
          <h3>正式版 · Windows 版</h3>
          <p>每 3 秒检测一次百度；断网时自动执行 HTTP 注销 → HTTP 登录（包含上面的 AC 参数与所选运营商），约 2 秒即可恢复。右键托盘图标可设置账号密码、运营商、开机启动和退出。</p>
        </div>
        <div class="help-card">
          <h3>测试用 · 手动点击测试版</h3>
          <p>仅用于测试：用真实 Edge 浏览器模拟手动操作（打开真实手动登录页、选择对应运营商、填写账号密码、点击登录）。正式使用请使用上面的 Windows 版。</p>
        </div>
        <div class="help-card">
          <h3>恢复流程</h3>
          <ol class="steps">
            <li>检测百度是否真实可达；</li>
            <li>确认 WLAN 连接到 cqjtu-wlan；</li>
            <li>门户注销（真实注销接口）；</li>
            <li>门户登录（带 AC 参数和运营商）；</li>
            <li>验证百度可达后才算成功。</li>
          </ol>
        </div>
        <div class="help-card">
          <h3>常见问题</h3>
          <p>如果一直显示离线，请先确认已连接 <span class="code">cqjtu-wlan</span>；若登录失败，检查账号密码和运营商是否填写正确。首次使用需要右键托盘图标填写自己的账号密码。发布版本不包含任何人的账号密码。</p>
        </div>
      </div>
    </section>
  </div>
  <div class="footer">重庆交通大学网络看门狗 · 本地离线面板</div>
</div>
<div id="toast" class="toast"></div>

<script>
let currentTab = 'settings';
function showTab(name) {
  currentTab = name === 'help' ? 'help' : 'settings';
  document.getElementById('pane-settings').hidden = currentTab !== 'settings';
  document.getElementById('pane-help').hidden = currentTab !== 'help';
  document.getElementById('tab-settings').classList.toggle('active', currentTab === 'settings');
  document.getElementById('tab-help').classList.toggle('active', currentTab === 'help');
  try {
    const url = new URL(window.location.href);
    if (currentTab === 'help') url.searchParams.set('tab', 'help'); else url.searchParams.delete('tab');
    window.history.replaceState({}, '', url);
  } catch (e) {}
}
function toast(msg, isError) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.className = 'toast show' + (isError ? ' error' : '');
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => { el.className = 'toast'; }, 2600);
}
function togglePassword() {
  const inp = document.getElementById('password');
  const btn = document.getElementById('togglePwd');
  if (inp.type === 'password') { inp.type = 'text'; btn.textContent = '隐藏'; }
  else { inp.type = 'password'; btn.textContent = '显示'; }
}
async function loadSettings() {
  try {
    const res = await fetch('/api/settings', {cache: 'no-store'});
    const data = await res.json();
    document.getElementById('account').value = data.account || '';
    document.getElementById('password').value = data.password || '';
    document.getElementById('isp').value = data.isp || 'telecom';
    document.getElementById('configPath').textContent = data.config_path || 'campus_settings.json';
  } catch (e) {
    toast('读取设置失败', true);
  }
}
async function saveSettings(ev) {
  ev.preventDefault();
  const account = document.getElementById('account').value.trim();
  const password = document.getElementById('password').value;
  const isp = document.getElementById('isp').value || 'telecom';
  const btn = document.getElementById('saveBtn');
  if (!account || !password) { toast('请填写账号和密码', true); return; }
  btn.disabled = true;
  document.getElementById('saveState').textContent = '保存中…';
  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({account, password, isp})
    });
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.error || 'save failed');
    toast('已保存，看门狗会自动使用新账号和运营商');
    document.getElementById('saveState').textContent = '已保存';
  } catch (e) {
    toast('保存失败：' + (e.message || '未知错误'), true);
    document.getElementById('saveState').textContent = '';
  } finally {
    btn.disabled = false;
  }
}
function classifyStatus(text) {
  const s = String(text || '').toLowerCase();
  if (s.includes('config') || s.includes('unconfigured')) return 'starting';
  if (s.startsWith('online') || s.includes('online')) return 'online';
  if (s.includes('recover')) return 'recovering';
  if (s.includes('offline') || s.includes('fail')) return 'offline';
  return 'starting';
}
async function refreshStatus() {
  try {
    const res = await fetch('/api/status', {cache: 'no-store'});
    const data = await res.json();
    const state = classifyStatus(data.status);
    const dot = document.getElementById('statusDot');
    dot.className = 'dot ' + (state === 'starting' ? '' : state);
    const labels = {online: '在线', recovering: '恢复中', offline: '已断开', starting: '启动中 / 未配置'};
    document.getElementById('statusText').textContent = labels[state] + ' · ' + (data.status || 'unknown');
  } catch (e) {
    document.getElementById('statusText').textContent = '状态未知';
  }
}
window.addEventListener('DOMContentLoaded', () => {
  const params = new URLSearchParams(window.location.search);
  showTab(params.get('tab') === 'help' ? 'help' : 'settings');
  loadSettings();
  refreshStatus();
  setInterval(refreshStatus, 4000);
  document.getElementById('settingsForm').addEventListener('submit', saveSettings);
});
</script>
</body>
</html>
"""


class _Handler(BaseHTTPRequestHandler):
    server_version = "CQJTUWatchdogPanel/2.0"

    def log_message(self, fmt, *args):
        return

    def _send(self, status, body, content_type="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, PAGE_HTML, "text/html; charset=utf-8")
            return
        if path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
            return
        if path == "/api/settings":
            cfg = config_store.load_settings()
            cfg["config_path"] = config_store.config_path()
            self._send(200, json.dumps(cfg, ensure_ascii=False))
            return
        if path == "/api/status":
            status = "unknown"
            try:
                if _STATUS_PROVIDER is not None:
                    status = str(_STATUS_PROVIDER())
            except Exception:
                status = "unknown"
            self._send(200, json.dumps({"status": status}, ensure_ascii=False))
            return
        self._send(404, json.dumps({"ok": False, "error": "not found"}))

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path != "/api/settings":
            self._send(404, json.dumps({"ok": False, "error": "not found"}))
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0 or length > 65536:
                raise ValueError("invalid body")
            raw = self.rfile.read(length).decode("utf-8", "replace")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("invalid json")
            cfg = config_store.save_settings(
                data.get("account"), data.get("password"), data.get("isp")
            )
            if _LOG_FUNC is not None:
                try:
                    _LOG_FUNC(
                        "settings saved via panel: account=%s isp=%s password=*** file=%s"
                        % (
                            cfg.get("account", ""),
                            cfg.get("isp", ""),
                            config_store.config_path(),
                        )
                    )
                except Exception:
                    pass
            self._send(200, json.dumps({"ok": True}, ensure_ascii=False))
        except ValueError as exc:
            self._send(400, json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        except Exception as exc:
            self._send(500, json.dumps({"ok": False, "error": repr(exc)}, ensure_ascii=False))


def _ensure_server():
    global _SERVER, _PORT
    with _SERVER_LOCK:
        if _SERVER is not None:
            return _PORT
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        server.daemon_threads = True
        port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever, name="settings-panel-server", daemon=True
        )
        thread.start()
        _SERVER = server
        _PORT = port
        return port


def _find_edge():
    for path in EDGE_CANDIDATES:
        if os.path.exists(path):
            return path
    return ""


def _open_window(url):
    edge = _find_edge()
    if edge:
        profile = os.path.join(BASE_DIR, "edge_ui_profile")
        args = [
            edge,
            "--app=" + url,
            "--user-data-dir=" + profile,
            "--no-first-run",
            "--no-default-browser-check",
            "--no-proxy-server",
            "--disable-sync",
            "--window-size=1040,820",
        ]
        try:
            proc = subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
            )
            with _PROCS_LOCK:
                _PANEL_PROCS.append(proc)
            return True
        except Exception:
            pass
    try:
        webbrowser.open(url)
        return True
    except Exception:
        return False


def _close_windows_by_title():
    """Close visible windows owned by OUR panel (matches the Chinese app title)."""
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        WM_CLOSE = 0x0010
        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lparam):
            try:
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value
                    if "重庆交通大学网络看门狗" in title and "设置与帮助" in title:
                        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
            return True

        user32.EnumWindows(EnumWindowsProc(_cb), 0)
    except Exception:
        pass


def close_all_windows():
    """Close every settings/help panel window (Edge app window or fallback browser).

    Called from the tray Exit action so exiting the tray icon also exits all
    windows spawned by this program instead of leaving an orphan panel behind.
    """
    with _PROCS_LOCK:
        procs = list(_PANEL_PROCS)
        _PANEL_PROCS.clear()
    for proc in procs:
        try:
            if proc.poll() is None:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                    timeout=5,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        except Exception:
            pass
    _close_windows_by_title()


def open_panel(tab="settings", status_provider=None, log_func=None):
    """Open the modern browser-style panel in an Edge app window."""
    global _STATUS_PROVIDER, _LOG_FUNC
    if status_provider is not None:
        _STATUS_PROVIDER = status_provider
    if log_func is not None:
        _LOG_FUNC = log_func
    try:
        port = _ensure_server()
        path = "/?tab=help" if tab == "help" else "/?tab=settings"
        url = "http://127.0.0.1:%d%s" % (port, path)
        ok = _open_window(url)
        if log_func is not None:
            try:
                log_func("panel opened: tab=%s url=%s ok=%s" % (tab, url, ok))
            except Exception:
                pass
        return ok
    except Exception as exc:
        if log_func is not None:
            try:
                log_func("panel open failed: %r" % (exc,))
            except Exception:
                pass
        return False