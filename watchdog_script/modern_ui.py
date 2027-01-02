# -*- coding: utf-8 -*-
"""Modern browser-style settings & help panel for the Windows watchdog EXEs.

The panel is a tiny localhost web app (stdlib only) shown in an Edge app window
(--app=http://127.0.0.1:port/). It edits account/password/ISP/network mode and provides a short user help page.
All console/log output is ASCII/English.
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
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
_OPEN_LOCK = threading.Lock()
_LAST_OPEN_TS = 0.0


PAGE_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>重庆交通大学网络看门狗 · 设置与帮助</title>
<link rel="icon" type="image/png" href="/app_icon.png">
<style>
:root {
  --text: #172033;
  --muted: #667085;
  --line: #e4eaf2;
  --blue: #2563eb;
  --teal: #0ea5a4;
  --green: #22c55e;
  --amber: #f59e0b;
  --red: #ef4444;
  --gray: #94a3b8;
  --shadow: 0 18px 50px rgba(37, 99, 235, .10);
}
* { box-sizing: border-box; }
html, body { min-height: 100%; }
body {
  margin: 0;
  color: var(--text);
  font-family: "Segoe UI Variable", "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", system-ui, -apple-system, sans-serif;
  background:
    radial-gradient(1000px 480px at 8% -10%, #dbeafe 0%, rgba(219,234,254,0) 60%),
    radial-gradient(900px 520px at 100% 0%, #ccfbf1 0%, rgba(204,251,241,0) 55%),
    linear-gradient(180deg, #f6f9fe 0%, #f1f6fb 100%);
}
.wrap { max-width: 760px; margin: 0 auto; padding: 22px 22px 28px; }
.topbar { display: flex; align-items: center; gap: 16px; margin-bottom: 14px; }
.logo {
  width: 48px; height: 48px; flex: 0 0 auto;
  filter: drop-shadow(0 10px 16px rgba(37, 99, 235, .22));
  display: flex; align-items: center; justify-content: center;
}
.logo img { width: 100%; height: 100%; display: block; }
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
.tab.active { background: linear-gradient(135deg, var(--blue), #0e9f9a); color: #fff; box-shadow: 0 6px 16px rgba(37,99,235,.22); }
.pane { padding: 20px 26px 22px; }
.pane[hidden] { display: none; }
h2 { margin: 0 0 6px; font-size: 18px; }
.hint { margin: 0 0 14px; color: var(--muted); font-size: 13.5px; line-height: 1.6; }
.field { margin-bottom: 12px; }
label { display: block; font-size: 13px; font-weight: 650; margin-bottom: 6px; color: #334155; }
.input-wrap { position: relative; }
input[type="text"], input[type="password"], select {
  width: 100%; height: 44px; padding: 0 14px; border-radius: 12px;
  border: 1px solid #d7e0ec; background: #fbfdff; color: var(--text);
  font-size: 15px; font-family: inherit; outline: none; transition: border-color .15s, box-shadow .15s;
}
select {
  appearance: none; cursor: pointer; padding-right: 40px;
  background-image: linear-gradient(45deg, transparent 50%, #64748b 50%), linear-gradient(135deg, #64748b 50%, transparent 50%);
  background-position: calc(100% - 21px) 19px, calc(100% - 15px) 19px;
  background-size: 6px 6px, 6px 6px; background-repeat: no-repeat;
}
input:focus, select:focus { border-color: #3b82f6; box-shadow: 0 0 0 4px rgba(59,130,246,.14); background-color: #fff; }
input::placeholder { color: #a0aec0; }
.eye {
  position: absolute; right: 6px; top: 6px; width: 48px; height: 32px;
  border: 0; border-radius: 8px; background: transparent; color: #64748b;
  cursor: pointer; font-size: 12px; font-family: inherit; white-space: nowrap;
}
.eye:hover { background: #eef4ff; color: #1d4ed8; }
.field-note { margin-top: 7px; color: var(--muted); font-size: 12.5px; }
.check-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.check-label { display: inline-flex; align-items: center; gap: 8px; font-size: 13px; font-weight: 650; color: #334155; cursor: pointer; margin: 0; }
.check-label input[type="checkbox"] { width: 17px; height: 17px; accent-color: var(--blue); margin: 0; cursor: pointer; }
.link-btn { appearance: none; border: 0; background: transparent; color: var(--blue); font-size: 12.5px; font-family: inherit; cursor: pointer; padding: 2px 0; white-space: nowrap; }
.link-btn:hover { text-decoration: underline; }
.project-link { color: var(--blue); word-break: break-all; text-decoration: none; }
.project-link:hover { text-decoration: underline; }
.form-row { display: flex; align-items: center; gap: 12px; margin-top: 16px; flex-wrap: wrap; }
.btn {
  appearance: none; border: 0; border-radius: 11px; padding: 10px 22px;
  font-size: 14px; font-weight: 650; font-family: inherit; cursor: pointer;
  background: linear-gradient(135deg, var(--blue), #0e9f9a); color: #fff;
  box-shadow: 0 8px 18px rgba(37,99,235,.20); transition: transform .08s, opacity .15s;
}
.btn:hover { opacity: .94; }
.btn:active { transform: translateY(1px); }
.btn:disabled { opacity: .55; cursor: default; }
.help-list { display: grid; gap: 12px; margin-top: 14px; }
.help-card { border: 1px solid #e5edf7; border-radius: 14px; padding: 16px 18px; background: #fbfdff; }
.help-card h3 { margin: 0 0 6px; font-size: 14px; color: #1e3a8a; }
.help-card p { margin: 0; color: #475569; font-size: 13px; line-height: 1.75; }
.log-table-wrap { max-height: 400px; overflow: auto; border: 1px solid #e5edf7; border-radius: 14px; background: #fbfdff; }
.log-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.log-table th, .log-table td { text-align: left; padding: 11px 14px; border-bottom: 1px solid #eaf0f8; vertical-align: top; }
.log-table th { position: sticky; top: 0; background: #f1f6fd; color: #334155; font-weight: 650; z-index: 1; }
.log-table tr:last-child td { border-bottom: 0; }
.log-table td.log-time { white-space: nowrap; color: #475569; font-variant-numeric: tabular-nums; width: 170px; }
.log-table td.log-empty { text-align: center; color: var(--muted); padding: 28px 14px; }
.toast {
  position: fixed; left: 50%; bottom: 26px; transform: translate(-50%, 20px);
  background: #0f172a; color: #fff; padding: 11px 18px; border-radius: 12px;
  font-size: 13px; box-shadow: 0 12px 30px rgba(15,23,42,.25);
  opacity: 0; pointer-events: none; transition: all .22s ease; z-index: 99;
}
.toast.show { opacity: 1; transform: translate(-50%, 0); }
.toast.error { background: #b91c1c; }
@media (max-width: 640px) {
  .wrap { padding: 18px 14px 30px; }
  .topbar { flex-wrap: wrap; }
  .status-pill { margin-left: 64px; }
  .pane { padding: 20px 18px 22px; }
}
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div class="logo" aria-hidden="true">
      <img src="/app_icon.png" alt="">
    </div>
    <div class="titlebox">
      <h1>重庆交通大学网络看门狗</h1>
      <div class="sub">账号设置与自动重连</div>
    </div>
    <div class="status-pill"><span id="statusDot" class="dot"></span><span id="statusText">读取中…</span></div>
  </div>

  <div class="card">
    <div class="tabs" role="tablist">
      <button id="tab-settings" class="tab active" type="button" onclick="showTab('settings')">账号设置</button>
      <button id="tab-logs" class="tab" type="button" onclick="showTab('logs')">断线日志</button>
      <button id="tab-help" class="tab" type="button" onclick="showTab('help')">使用帮助</button>
    </div>

    <section id="pane-settings" class="pane">
      <h2>账号设置</h2>
      <p class="hint">保存后立即生效；账号密码只保存在本机。</p>
      <form id="settingsForm" autocomplete="off">
        <div class="field">
          <label for="account">校园网账号</label>
          <input id="account" name="account" type="text" placeholder="教工号或学号" autocomplete="username" spellcheck="false">
        </div>
        <div class="field">
          <label for="password">密码</label>
          <div class="input-wrap">
            <input id="password" name="password" type="password" placeholder="初始密码为身份证后6位" autocomplete="current-password">
            <button class="eye" type="button" id="togglePwd" onclick="togglePassword()">显示</button>
          </div>
        </div>
        <div class="field">
          <label for="isp">运营商</label>
          <select id="isp" name="isp">
            <option value="telecom">电信</option>
            <option value="cmcc">移动</option>
            <option value="unicom">联通</option>
            <option value="campus">校园网</option>
          </select>
        </div>
        <div class="form-row">
          <button id="saveBtn" class="btn" type="submit">保存设置</button>
          <span id="saveState" class="field-note" style="margin:0;"></span>
        </div>
      </form>
    </section>

    <section id="pane-logs" class="pane" hidden>
      <h2>断线日志</h2>
      <p class="hint">默认自动记录。仅记录看门狗运行期间、网络链路正常但被运营商主动断开的时刻；手动停止、注销或断开网络不记录。</p>
      <div class="log-table-wrap">
        <table class="log-table">
          <thead><tr><th>时间</th><th>断线详情</th></tr></thead>
          <tbody id="logBody"><tr><td colspan="2" class="log-empty">加载中…</td></tr></tbody>
        </table>
      </div>
    </section>

    <section id="pane-help" class="pane" hidden>
      <h2>使用帮助</h2>
      <div class="help-list">
        <div class="help-card">
          <h3>自动重连</h3>
          <p>填好账号、密码并选择运营商后点击保存。看门狗会自动识别当前连接的是有线还是无线网络，断线时自动重连；断线和恢复都会在右下角弹出通知。</p>
        </div>
        <div class="help-card">
          <h3>状态与托盘</h3>
          <p>绿色在线、橙色恢复中、红色已断开、灰色启动中或未配置。右键托盘图标可切换运营商、设置开机启动、立即重连或退出。</p>
        </div>
        <div class="help-card">
          <h3>断线日志</h3>
          <p>断线日志默认自动记录，无需手动开启。点击“断线日志”标签可查看历史记录：只记录看门狗运行期间、网络链路仍然正常但被运营商主动断开的时刻；手动停止、注销或断开网络不会记录。</p>
        </div>
        <div class="help-card">
          <h3>关于项目</h3>
          <p>项目主页：<a class="project-link" href="https://github.com/zyjdmmm/CQJTU-Net-Watchdog" onclick="openProject(); return false;">https://github.com/zyjdmmm/CQJTU-Net-Watchdog</a></p>
          <div class="form-row" style="margin-top:10px;"><button class="link-btn" type="button" onclick="openProject()">打开 GitHub 项目主页</button></div>
        </div>
      </div>
    </section>
  </div>
</div>
<div id="toast" class="toast"></div>

<script>
let currentTab = 'settings';
function showTab(name) {
  currentTab = (name === 'help' || name === 'logs') ? name : 'settings';
  const titles = {
    settings: '重庆交通大学网络看门狗 · 设置与帮助',
    logs: '重庆交通大学网络看门狗 · 断线日志',
    help: '重庆交通大学网络看门狗 · 使用帮助'
  };
  document.title = titles[currentTab];
  document.getElementById('pane-settings').hidden = currentTab !== 'settings';
  document.getElementById('pane-logs').hidden = currentTab !== 'logs';
  document.getElementById('pane-help').hidden = currentTab !== 'help';
  document.getElementById('tab-settings').classList.toggle('active', currentTab === 'settings');
  document.getElementById('tab-logs').classList.toggle('active', currentTab === 'logs');
  document.getElementById('tab-help').classList.toggle('active', currentTab === 'help');
  try {
    const url = new URL(window.location.href);
    if (currentTab === 'settings') url.searchParams.delete('tab'); else url.searchParams.set('tab', currentTab);
    window.history.replaceState({}, '', url);
  } catch (e) {}
  if (currentTab === 'logs') loadDisconnectLogs();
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
  } catch (e) {
    toast('读取设置失败', true);
  }
}
function renderDisconnectLogs(entries) {
  const body = document.getElementById('logBody');
  body.textContent = '';
  if (!entries || !entries.length) {
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.colSpan = 2;
    td.className = 'log-empty';
    td.textContent = '暂无运营商主动断线记录';
    tr.appendChild(td);
    body.appendChild(tr);
    return;
  }
  entries.forEach(item => {
    const tr = document.createElement('tr');
    const timeTd = document.createElement('td');
    timeTd.className = 'log-time';
    timeTd.textContent = item.time || '--';
    const detailTd = document.createElement('td');
    detailTd.textContent = item.detail || '';
    tr.appendChild(timeTd);
    tr.appendChild(detailTd);
    body.appendChild(tr);
  });
}
async function loadDisconnectLogs() {
  try {
    const res = await fetch('/api/disconnect-log', {cache: 'no-store'});
    const data = await res.json();
    if (!res.ok || data.ok === false) throw new Error(data.error || '读取失败');
    renderDisconnectLogs(data.entries || []);
  } catch (e) {
    const body = document.getElementById('logBody');
    body.textContent = '';
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.colSpan = 2;
    td.className = 'log-empty';
    td.textContent = '读取断线日志失败';
    tr.appendChild(td);
    body.appendChild(tr);
  }
}
function openProject() {
  fetch('/api/open-project', {method: 'POST'}).catch(() => {
    window.open('https://github.com/zyjdmmm/CQJTU-Net-Watchdog', '_blank');
  });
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
    toast('已保存，看门狗会自动使用新设置');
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
    document.getElementById('statusText').textContent = labels[state];
  } catch (e) {
    document.getElementById('statusText').textContent = '状态未知';
  }
}
window.addEventListener('DOMContentLoaded', () => {
  const params = new URLSearchParams(window.location.search);
  const requestedTab = params.get('tab');
  showTab(requestedTab === 'help' ? 'help' : (requestedTab === 'logs' ? 'logs' : 'settings'));
  loadSettings();
  refreshStatus();
  setInterval(() => {
    refreshStatus();
    if (currentTab === 'logs') loadDisconnectLogs();
  }, 4000);
  document.getElementById('settingsForm').addEventListener('submit', saveSettings);
});
</script>
</body>
</html>
"""


def _open_external_url(url):
    try:
        if os.name == "nt":
            os.startfile(url)  # type: ignore[attr-defined]
            return True
    except Exception:
        pass
    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False


def _open_local_path(path):
    try:
        if os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
            return True
    except Exception:
        pass
    try:
        return bool(webbrowser.open("file://" + urllib.parse.quote(path)))
    except Exception:
        return False


class _Handler(BaseHTTPRequestHandler):
    server_version = "CQJTUWatchdogPanel/2.10"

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
        if path in ("/favicon.ico", "/app_icon.png"):
            base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
            icon_path = os.path.join(base_dir, "assets", "app_icon.png")
            try:
                with open(icon_path, "rb") as fh:
                    self._send(200, fh.read(), "image/png")
            except Exception:
                self._send(204, b"", "image/png")
            return
        if path == "/api/settings":
            self._send(200, json.dumps(config_store.load_settings(), ensure_ascii=False))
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
        if path == "/api/disconnect-log":
            entries = config_store.read_disconnect_events(500)
            self._send(
                200,
                json.dumps({"ok": True, "entries": entries}, ensure_ascii=False),
            )
            return
        self._send(404, json.dumps({"ok": False, "error": "not found"}))

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/open-project":
            opened = _open_external_url(config_store.PROJECT_URL)
            self._send(200, json.dumps({"ok": True, "opened": opened}, ensure_ascii=False))
            return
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
                data.get("account"),
                data.get("password"),
                data.get("isp"),
            )
            if _LOG_FUNC is not None:
                try:
                    raw_account = str(cfg.get("account", ""))
                    masked_account = (raw_account[:4] + "***") if len(raw_account) > 4 else "***"
                    _LOG_FUNC(
                        "settings saved via panel: account=%s isp=%s password=*** file=%s"
                        % (
                            masked_account,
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
        profile = config_store.UI_PROFILE_DIR
        try:
            os.makedirs(profile, exist_ok=True)
        except Exception:
            pass
        args = [
            edge,
            "--app=" + url,
            "--user-data-dir=" + profile,
            "--no-first-run",
            "--no-default-browser-check",
            "--no-proxy-server",
            "--disable-sync",
            "--window-size=760,720",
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


def _prepare_user32():
    user32 = ctypes.windll.user32
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.IsWindowVisible.restype = ctypes.c_bool
    user32.IsIconic.argtypes = [ctypes.c_void_p]
    user32.IsIconic.restype = ctypes.c_bool
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.ShowWindow.restype = ctypes.c_bool
    user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
    user32.BringWindowToTop.restype = ctypes.c_bool
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    user32.SetForegroundWindow.restype = ctypes.c_bool
    user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.PostMessageW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    user32.PostMessageW.restype = ctypes.c_bool
    return user32


def _panel_title_matches(title, tab=None):
    if "重庆交通大学网络看门狗" not in title:
        return False
    if tab == "help":
        return "使用帮助" in title
    if tab == "logs":
        return "断线日志" in title
    if tab == "settings":
        return "设置与帮助" in title
    return "设置与帮助" in title or "使用帮助" in title or "断线日志" in title


def _panel_window_handles(tab=None):
    if os.name != "nt":
        return []
    handles = []
    try:
        user32 = _prepare_user32()
        EnumWindowsProc = ctypes.WINFUNCTYPE(
            ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p
        )

        def _cb(hwnd, _lparam):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if _panel_title_matches(buf.value, tab):
                        handles.append(hwnd)
            except Exception:
                pass
            return True

        user32.EnumWindows(EnumWindowsProc(_cb), 0)
    except Exception:
        pass
    return handles


def _focus_existing_window(tab="settings", wait_seconds=0.0):
    """Bring an existing main panel window to the front instead of opening another."""
    if os.name != "nt":
        return False
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while True:
        handles = _panel_window_handles(tab)
        if handles:
            try:
                user32 = _prepare_user32()
                hwnd = handles[0]
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                else:
                    user32.ShowWindow(hwnd, 5)  # SW_SHOW
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                return True
            except Exception:
                pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def _close_windows_by_title():
    """Close visible windows owned by OUR panel (matches the Chinese app title)."""
    if os.name != "nt":
        return
    try:
        user32 = _prepare_user32()
        for hwnd in _panel_window_handles():
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    except Exception:
        pass


def create_activation_event(name):
    """Create the auto-reset Win32 event used to wake an already-running instance."""
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateEventW.restype = ctypes.c_void_p
        kernel32.CreateEventW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_bool,
            ctypes.c_bool,
            ctypes.c_wchar_p,
        ]
        handle = kernel32.CreateEventW(None, False, False, name)
        return handle or None
    except Exception:
        return None


def signal_activation_event(name, wait_seconds=1.5):
    """Signal the existing instance to open its main window (retry during startup)."""
    if os.name != "nt":
        return False
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenEventW.restype = ctypes.c_void_p
        kernel32.OpenEventW.argtypes = [ctypes.c_uint, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.SetEvent.argtypes = [ctypes.c_void_p]
        kernel32.SetEvent.restype = ctypes.c_bool
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
    except Exception:
        return False
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while True:
        try:
            handle = kernel32.OpenEventW(0x0002, False, name)  # EVENT_MODIFY_STATE
            if handle:
                try:
                    return bool(kernel32.SetEvent(handle))
                finally:
                    kernel32.CloseHandle(handle)
        except Exception:
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.12)


def listen_activation_event(handle, stop_event, callback, log_func=None):
    """Wait for activation requests from subsequent double-clicks until exit."""
    if os.name != "nt" or not handle:
        return
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.WaitForSingleObject.restype = ctypes.c_uint32
    except Exception:
        return
    while not stop_event.is_set():
        rc = kernel32.WaitForSingleObject(handle, 250)
        if rc == 0:  # WAIT_OBJECT_0
            if stop_event.is_set():
                break
            try:
                callback()
            except Exception as exc:
                if log_func is not None:
                    try:
                        log_func("activation callback failed: %r" % (exc,))
                    except Exception:
                        pass
        elif rc == 0x102:  # WAIT_TIMEOUT
            continue
        else:
            time.sleep(0.5)


def close_activation_event(handle):
    if os.name != "nt" or not handle:
        return
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        kernel32.CloseHandle(handle)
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


def _has_live_panel_process():
    with _PROCS_LOCK:
        _PANEL_PROCS[:] = [proc for proc in _PANEL_PROCS if proc.poll() is None]
        return bool(_PANEL_PROCS)


def open_panel(tab="settings", status_provider=None, log_func=None):
    """Open (or focus) the modern browser-style panel in an Edge app window."""
    global _STATUS_PROVIDER, _LOG_FUNC, _LAST_OPEN_TS
    if status_provider is not None:
        _STATUS_PROVIDER = status_provider
    if log_func is not None:
        _LOG_FUNC = log_func
    with _OPEN_LOCK:
        try:
            if _focus_existing_window(tab):
                if log_func is not None:
                    try:
                        log_func("panel focused existing window: tab=%s" % tab)
                    except Exception:
                        pass
                return True
            # A second click may arrive right after the first window was spawned;
            # wait briefly for Edge to create its window before spawning another.
            if _LAST_OPEN_TS and (time.monotonic() - _LAST_OPEN_TS) < 10.0:
                if _has_live_panel_process() and _focus_existing_window(
                    tab, wait_seconds=1.8
                ):
                    if log_func is not None:
                        try:
                            log_func("panel focused freshly-opened window: tab=%s" % tab)
                        except Exception:
                            pass
                    return True
            port = _ensure_server()
            if tab == "help":
                path = "/?tab=help"
            elif tab == "logs":
                path = "/?tab=logs"
            else:
                path = "/?tab=settings"
            url = "http://127.0.0.1:%d%s" % (port, path)
            _LAST_OPEN_TS = time.monotonic()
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