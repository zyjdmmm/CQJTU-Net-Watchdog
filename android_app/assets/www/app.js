(function () {
  "use strict";

  var bridge = window.AndroidBridge || null;
  var status = null;
  var settingsLoaded = false;
  var toastTimer = null;
  var initialTabChosen = false;
  var currentTab = "status";
  var logsLoading = false;
  var keepAliveSeen = false;
  var keepAliveLast = null;

  function $(id) { return document.getElementById(id); }

  function parseJson(text, fallback) {
    try { return JSON.parse(text); } catch (e) { return fallback; }
  }

  function toast(message, isError) {
    var el = $("toast");
    if (!el) return;
    el.textContent = message;
    el.className = "toast show" + (isError ? " error" : "");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.className = "toast"; }, 2400);
  }

  function setStateClass(el, state) {
    if (!el) return;
    el.className = el.className.replace(/\b(online|recovering|offline|starting|stopped|paused)\b/g, "").trim();
    el.classList.add(state || "stopped");
  }

  function showTab(name) {
    currentTab = ["status", "settings", "logs", "help"].includes(name) ? name : "status";
    ["status", "settings", "logs", "help"].forEach(function (t) {
      var tab = $("tab-" + t);
      var pane = $("pane-" + t);
      if (tab) tab.classList.toggle("active", t === currentTab);
      if (pane) pane.hidden = (t !== currentTab);
    });
    if (currentTab === "logs") loadDisconnectLogs();
    try { window.scrollTo({ top: 0, behavior: "smooth" }); } catch (e) { window.scrollTo(0, 0); }
  }

  function setTag(id, ok, okText, warnText) {
    var el = $(id);
    if (!el) return;
    el.textContent = ok ? okText : warnText;
    el.className = "tag " + (ok ? "ok" : "warn");
  }

  function fillSettings() {
    if (!bridge) return;
    var s = parseJson(bridge.getSettings(), {}) || {};
    $("account").value = s.account || "";
    $("password").value = s.password || "";
    var isp = s.isp || "telecom";
    if (!["telecom", "cmcc", "unicom", "campus"].includes(isp)) isp = "telecom";
    $("isp").value = isp;
    settingsLoaded = true;
  }

  function renderDisconnectLogs(text) {
    var body = $("logBody");
    if (!body) return;
    body.textContent = "";
    var rawLines = String(text || "").split(/\r?\n/);
    var rows = [];
    rawLines.forEach(function (line) {
      var t = line.trim();
      if (!t || t.charAt(0) === "#") return;
      var m = t.match(/^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s+(.*)$/);
      if (m) rows.push({time: m[1], detail: m[2]});
      else rows.push({time: "--", detail: t});
    });
    rows.reverse();
    if (!rows.length) {
      var trEmpty = document.createElement("tr");
      var tdEmpty = document.createElement("td");
      tdEmpty.colSpan = 2;
      tdEmpty.className = "log-empty";
      tdEmpty.textContent = "暂无运营商主动断线记录";
      trEmpty.appendChild(tdEmpty);
      body.appendChild(trEmpty);
      return;
    }
    rows.forEach(function (item) {
      var tr = document.createElement("tr");
      var tdTime = document.createElement("td");
      tdTime.className = "log-time";
      tdTime.textContent = item.time;
      var tdDetail = document.createElement("td");
      tdDetail.textContent = item.detail;
      tr.appendChild(tdTime);
      tr.appendChild(tdDetail);
      body.appendChild(tr);
    });
  }

  function loadDisconnectLogs() {
    var body = $("logBody");
    if (!body || logsLoading) return;
    if (!bridge) {
      renderDisconnectLogs("");
      return;
    }
    logsLoading = true;
    try {
      renderDisconnectLogs(bridge.getDisconnectLog());
    } catch (e) {
      renderDisconnectLogs("");
    } finally {
      logsLoading = false;
    }
  }

  function refresh() {
    if (!bridge) {
      $("detail").textContent = "请在 Android 应用内打开此页面。";
      return;
    }
    var st = parseJson(bridge.getStatus(), null);
    if (!st) return;
    status = st;

    var state = st.state || "stopped";
    document.body.setAttribute("data-state", state);
    setStateClass($("statusDot"), state);
    setStateClass($("bigDot"), state);
    $("statusText").textContent = st.text || "未知";
    $("bigText").textContent = st.text || "未知";
    $("detail").textContent = st.detail || "";

    var badge = $("heroBadge");
    if (badge) {
      badge.textContent = st.running
        ? (state === "paused" ? "运行中 · 息屏暂停" : "运行中 · " + (state === "online" ? "守护正常" : "持续守护"))
        : "未运行";
    }

    var btnToggle = $("btnToggle");
    if (st.running) {
      btnToggle.textContent = "停止看门狗";
      btnToggle.className = "btn danger";
    } else {
      btnToggle.textContent = "启动看门狗";
      btnToggle.className = "btn primary";
    }
    var btnReconnect = $("btnReconnect");
    btnReconnect.disabled = !st.running || state === "recovering" || state === "paused";
    $("btnPortal").disabled = false;

    var configured = !!st.configured;
    $("firstRunNotice").hidden = configured;
    $("saveBtn").textContent = st.running ? "保存设置" : "保存并启动看门狗";

    var notifOk = !!st.notificationEnabled;
    setTag("notifTag", notifOk, "已开启", "未开启");
    var btnNotif = $("btnNotif");
    // Keep this button always clickable so MIUI/HyperOS users can open the
    // notification page and mark the app's notifications as important again.
    btnNotif.disabled = false;
    btnNotif.textContent = notifOk ? "通知设置" : "开启通知";

    var keepAliveReady = st.keepAliveReady !== undefined ? !!st.keepAliveReady : !!st.batteryIgnored;
    var keepAliveSwitch = $("keepAliveSwitch");
    var keepAliveHint = $("keepAliveHint");
    setTag("keepAliveTag", keepAliveReady, "已开启", "未开启");
    if (keepAliveSwitch) keepAliveSwitch.checked = keepAliveReady;
    if (keepAliveHint) {
      keepAliveHint.textContent = keepAliveReady
        ? "已开启后台保活；亮屏时持续检测，息屏后自动暂停省电，点亮屏幕后自动恢复。"
        : "打开右侧开关，在系统弹窗点一次“允许”即可开启；关闭无需进入系统设置。";
    }
    if (keepAliveSeen && keepAliveLast === false && keepAliveReady) {
      toast("后台保活已开启");
    }
    keepAliveSeen = true;
    keepAliveLast = keepAliveReady;

    if (!initialTabChosen) {
      initialTabChosen = true;
      if (!configured) {
        showTab("settings");
      }
    }
  }

  function toggleWatchdog() {
    if (!bridge || !status) return;
    if (status.running) {
      var r = parseJson(bridge.stopWatchdog(), { ok: true });
      if (r.ok === false) { toast(r.error || "停止失败", true); return; }
      toast("已停止看门狗");
      setTimeout(refresh, 350);
      return;
    }
    if (!status.configured) {
      showTab("settings");
      toast("请先确认账号设置并保存");
      return;
    }
    var res = parseJson(bridge.startWatchdog(), {});
    if (res.ok === false) { toast(res.error || "启动失败", true); return; }
    toast("看门狗已启动");
    setTimeout(refresh, 500);
  }

  function saveSettings(ev) {
    ev.preventDefault();
    if (!bridge) return;
    var account = $("account").value.trim();
    var password = $("password").value;
    var isp = $("isp").value || "telecom";
    var logDisconnects = true;
    // AC parameters are fully automatic; never read user overrides.
    var acIp = "";
    var acName = "";
    var errEl = $("saveState");
    errEl.hidden = true;
    if (!account) { errEl.textContent = "账号不能为空"; errEl.hidden = false; return; }
    if (!password) { errEl.textContent = "密码不能为空"; errEl.hidden = false; return; }
    var res = parseJson(bridge.saveSettings(account, password, isp, acIp, acName, logDisconnects), {});
    if (res.ok === false) {
      errEl.textContent = res.error || "保存失败";
      errEl.hidden = false;
      toast(res.error || "保存失败", true);
      return;
    }
    $("isp").value = isp;
    var started = false;
    if (!status || !status.running) {
      var startRes = parseJson(bridge.startWatchdog(), {});
      started = startRes.ok !== false;
    }
    toast(started ? "设置已保存，看门狗已启动" : "设置已保存，立即生效");
    settingsLoaded = true;
    showTab("status");
    setTimeout(refresh, 450);
    setTimeout(refresh, 1200);
  }

  function reconnectNow() {
    if (!bridge) return;
    var res = parseJson(bridge.reconnectNow(), {});
    if (res.ok === false) { toast(res.error || "无法重连", true); return; }
    toast("已请求立即重连，正在恢复登录…");
    setTimeout(refresh, 500);
  }

  function bindEvents() {
    document.querySelectorAll(".tab").forEach(function (btn) {
      btn.addEventListener("click", function () {
        showTab(btn.getAttribute("data-tab"));
        if (btn.getAttribute("data-tab") === "settings" && !settingsLoaded) fillSettings();
      });
    });
    $("btnToggle").addEventListener("click", toggleWatchdog);
    $("btnReconnect").addEventListener("click", reconnectNow);
    $("btnPortal").addEventListener("click", function () {
      if (!bridge) return;
      bridge.openPortal();
      toast("已打开门户网页，可手动登录");
    });
    $("btnNotif").addEventListener("click", function () {
      if (!bridge) return;
      bridge.openNotificationSettings();
    });
    $("keepAliveSwitch").addEventListener("change", function () {
      if (!bridge) return;
      var wantOn = this.checked;
      if (wantOn) {
        var res = parseJson(bridge.enableKeepAlive(), {});
        if (res.ok === false) {
          var latest = parseJson(bridge.getStatus(), null) || {};
          this.checked = !!(latest.keepAliveReady !== undefined ? latest.keepAliveReady : latest.batteryIgnored);
          toast(res.error || "无法打开系统设置", true);
          return;
        }
        if (res.already) {
          setTimeout(refresh, 150);
        } else {
          toast("请在系统弹窗中点“允许”");
          setTimeout(refresh, 900);
        }
      } else {
        var res2 = parseJson(bridge.disableKeepAlive(), {});
        if (res2.ok === false) {
          this.checked = true;
          toast(res2.error || "关闭失败", true);
          return;
        }
        toast("已关闭后台保活");
        setTimeout(refresh, 150);
      }
    });
    $("togglePwd").addEventListener("click", function () {
      var pwd = $("password");
      if (pwd.type === "password") {
        pwd.type = "text";
        this.textContent = "隐藏";
      } else {
        pwd.type = "password";
        this.textContent = "显示";
      }
    });
    $("btnProject").addEventListener("click", function () {
      if (!bridge) return;
      bridge.openProject();
    });
    $("settingsForm").addEventListener("submit", saveSettings);
  }

  window.__refreshFromNative = function () { refresh(); };

  bindEvents();
  fillSettings();
  refresh();
  setInterval(function () {
    refresh();
    if (currentTab === "logs") loadDisconnectLogs();
  }, 1000);
})();