package com.cqjtu.campusnet;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.provider.Settings;
import android.util.Log;
import android.view.View;
import android.webkit.ConsoleMessage;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import org.json.JSONObject;

/** Single-screen app hosting the local modern Web UI and bridging to the watchdog service. */
public class MainActivity extends Activity {
    private static final String TAG = "CampusNetWatchdog";
    private static final int REQ_NOTIFICATIONS = 1001;

    private WebView webView;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        // Ensure both notification channels exist before the WebView asks for status,
        // so the status tag is accurate even before the service is started.
        WatchdogService.ensureNotificationChannels(this);
        try {
            getWindow().setStatusBarColor(Color.parseColor("#EEF5FF"));
            getWindow().setNavigationBarColor(Color.parseColor("#F3F7FC"));
            int flags = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
            if (Build.VERSION.SDK_INT >= 27) {
                flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            }
            getWindow().getDecorView().setSystemUiVisibility(flags);
        } catch (Throwable ignored) {}

        webView = new WebView(this);
        webView.setBackgroundColor(Color.parseColor("#F3F7FC"));
        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setAllowFileAccess(true);
        ws.setAllowContentAccess(false);
        ws.setAllowFileAccessFromFileURLs(false);
        ws.setAllowUniversalAccessFromFileURLs(false);
        ws.setSupportZoom(false);
        ws.setBuiltInZoomControls(false);
        ws.setTextZoom(100);
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage cm) {
                Log.i(TAG, "console: " + cm.message() + " @" + cm.lineNumber());
                return true;
            }
        });
        webView.setWebViewClient(new WebViewClient());
        webView.addJavascriptInterface(new Bridge(), "AndroidBridge");
        setContentView(webView);
        webView.loadUrl("file:///android_asset/www/index.html");

        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] { Manifest.permission.POST_NOTIFICATIONS }, REQ_NOTIFICATIONS);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) webView.onResume();
        // If the user left the watchdog running, opening the app or returning to it
        // restarts or resyncs the foreground service (e.g. after the battery dialog).
        if (AppConfig.isConfigured(this) && AppConfig.wantRunning(this)) {
            startServiceAction(WatchdogService.ACTION_START);
        }
        if (webView != null) {
            webView.evaluateJavascript(
                    "window.__refreshFromNative && window.__refreshFromNative()", null);
        }
    }

    @Override
    protected void onPause() {
        if (webView != null) webView.onPause();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        if (webView != null) {
            webView.removeJavascriptInterface("AndroidBridge");
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_NOTIFICATIONS) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            Toast.makeText(this, granted ? "通知权限已允许" : "通知权限未允许，可在设置中开启", Toast.LENGTH_SHORT).show();
            if (webView != null) {
                webView.evaluateJavascript("window.__refreshFromNative && window.__refreshFromNative()", null);
            }
        }
    }

    private boolean startServiceAction(String action) {
        try {
            Intent i = new Intent(this, WatchdogService.class).setAction(action);
            if (WatchdogService.ACTION_START.equals(action)) {
                if (Build.VERSION.SDK_INT >= 26) {
                    startForegroundService(i);
                } else {
                    startService(i);
                }
            } else {
                startService(i);
            }
            return true;
        } catch (Throwable t) {
            Log.e(TAG, "start service action failed (" + action + "): " + t);
            runOnUiThread(() -> Toast.makeText(MainActivity.this, "启动看门狗失败，请重试", Toast.LENGTH_SHORT).show());
            return false;
        }
    }

    private static String okJson() {
        return "{\"ok\":true}";
    }

    private static String errorJson(String message) {
        try {
            JSONObject o = new JSONObject();
            o.put("ok", false);
            o.put("error", message == null ? "操作失败" : message);
            return o.toString();
        } catch (Throwable t) {
            return "{\"ok\":false,\"error\":\"operation failed\"}";
        }
    }

    public class Bridge {
        @JavascriptInterface
        public String getSettings() {
            try {
                AppConfig.Settings s = AppConfig.load(MainActivity.this);
                JSONObject o = new JSONObject();
                o.put("account", s.account);
                o.put("password", s.password);
                o.put("isp", s.isp);
                o.put("acIp", s.acIp);
                o.put("acName", s.acName);
                o.put("log_disconnects", s.logDisconnects);
                o.put("configured", AppConfig.isConfigured(MainActivity.this));
                return o.toString();
            } catch (Throwable t) {
                Log.e(TAG, "getSettings failed: " + t);
                return "{}";
            }
        }

        @JavascriptInterface
        public String saveSettings(String account, String password, String isp, String acIp, String acName, boolean logDisconnects) {
            try {
                String acc = account == null ? "" : account.trim();
                String pwd = password == null ? "" : password;
                if (acc.isEmpty()) return errorJson("账号不能为空");
                if (pwd.isEmpty()) return errorJson("密码不能为空");
                String normalizedIsp = AppConfig.normalizeIsp(isp);
                String normalizedAcIp = acIp == null ? "" : acIp.trim();
                String normalizedAcName = acName == null ? "" : acName.trim();
                AppConfig.save(MainActivity.this, acc, pwd, normalizedIsp, normalizedAcIp, normalizedAcName, logDisconnects);
                Log.i(TAG, "settings saved isp=" + normalizedIsp + " ac_ip=" + normalizedAcIp
                        + " log_disconnects=" + logDisconnects);
                return okJson();
            } catch (Throwable t) {
                Log.e(TAG, "saveSettings failed: " + t);
                return errorJson("保存失败：" + t.getMessage());
            }
        }

        @JavascriptInterface
        public String getStatus() {
            try {
                JSONObject o = new JSONObject();
                o.put("running", WatchdogState.running);
                o.put("configured", AppConfig.isConfigured(MainActivity.this));
                o.put("wantRunning", AppConfig.wantRunning(MainActivity.this));
                o.put("state", WatchdogState.state);
                o.put("text", WatchdogState.text);
                o.put("detail", WatchdogState.detail);
                o.put("wifiConnected", WatchdogState.wifiConnected);
                o.put("ip", WatchdogState.ip);
                o.put("lastCheck", WatchdogState.lastCheck);
                o.put("lastRecover", WatchdogState.lastRecover);

                o.put("notificationEnabled",
                        WatchdogService.areNotificationsReady(MainActivity.this));

                boolean batteryIgnored = false;
                try {
                    PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
                    batteryIgnored = pm != null && pm.isIgnoringBatteryOptimizations(getPackageName());
                } catch (Throwable ignored) {}
                o.put("batteryIgnored", batteryIgnored);
                boolean keepAliveEnabled = AppConfig.isKeepAliveEnabled(MainActivity.this);
                o.put("keepAliveEnabled", keepAliveEnabled);
                o.put("keepAliveReady", keepAliveEnabled && batteryIgnored);
                String version = "2.7";
                try {
                    PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
                    if (pi != null && pi.versionName != null && !pi.versionName.isEmpty()) {
                        version = pi.versionName;
                    }
                } catch (Throwable ignored) {}
                o.put("version", version);
                return o.toString();
            } catch (Throwable t) {
                Log.e(TAG, "getStatus failed: " + t);
                return "{}";
            }
        }

        @JavascriptInterface
        public String startWatchdog() {
            if (!AppConfig.isConfigured(MainActivity.this)) {
                return errorJson("请先保存账号设置");
            }
            AppConfig.setWantRunning(MainActivity.this, true);
            runOnUiThread(() -> startServiceAction(WatchdogService.ACTION_START));
            return okJson();
        }

        @JavascriptInterface
        public String stopWatchdog() {
            AppConfig.markManualDisconnect(MainActivity.this, "stop_button");
            AppConfig.setWantRunning(MainActivity.this, false);
            if (WatchdogState.running) {
                runOnUiThread(() -> startServiceAction(WatchdogService.ACTION_STOP));
            }
            WatchdogState.setStopped();
            return okJson();
        }

        @JavascriptInterface
        public String reconnectNow() {
            if (!WatchdogState.running) {
                return errorJson("看门狗未启动");
            }
            runOnUiThread(() -> startServiceAction(WatchdogService.ACTION_RECONNECT));
            return okJson();
        }

        @JavascriptInterface
        public String openPortal() {
            // The portal is mainly used to log out / log in manually; remember
            // this explicit user action so a following offline probe is not
            // mistaken for an operator-initiated disconnect.
            AppConfig.markManualDisconnect(MainActivity.this, "open_portal");
            runOnUiThread(() -> {
                try {
                    Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse(AppConfig.PORTAL_URL));
                    i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(i);
                } catch (Throwable t) {
                    Log.e(TAG, "openPortal failed: " + t);
                    Toast.makeText(MainActivity.this, "无法打开浏览器", Toast.LENGTH_SHORT).show();
                }
            });
            return okJson();
        }

        @JavascriptInterface
        public String getDisconnectLog() {
            try {
                return DisconnectLog.readTail(MainActivity.this, 200);
            } catch (Throwable t) {
                Log.e(TAG, "getDisconnectLog failed: " + t);
                return "";
            }
        }

        @JavascriptInterface
        public String openProject() {
            runOnUiThread(() -> {
                try {
                    Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse(AppConfig.PROJECT_URL));
                    i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(i);
                } catch (Throwable t) {
                    Log.e(TAG, "openProject failed: " + t);
                    Toast.makeText(MainActivity.this,
                            "无法打开浏览器，请访问 " + AppConfig.PROJECT_URL,
                            Toast.LENGTH_LONG).show();
                }
            });
            return okJson();
        }

        /** One-switch background keep-alive using the standard system battery exemption dialog. */
        @JavascriptInterface
        public String enableKeepAlive() {
            try {
                AppConfig.setKeepAliveEnabled(MainActivity.this, true);
                if (WatchdogState.running) {
                    runOnUiThread(() -> startServiceAction(WatchdogService.ACTION_START));
                }
                PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
                boolean ignored = pm != null && pm.isIgnoringBatteryOptimizations(getPackageName());
                JSONObject o = new JSONObject();
                o.put("ok", true);
                o.put("already", ignored);
                o.put("started", !ignored);
                if (!ignored) runOnUiThread(() -> openBatteryOptimizationDialog());
                return o.toString();
            } catch (Throwable t) {
                Log.e(TAG, "enableKeepAlive failed: " + t);
                return errorJson("无法打开系统设置");
            }
        }

        /** Turns the app's keep-alive off immediately: no system-settings detour, and
         *  WatchdogService releases its WakeLock / Wi-Fi Lock on the next action. */
        @JavascriptInterface
        public String disableKeepAlive() {
            try {
                AppConfig.setKeepAliveEnabled(MainActivity.this, false);
                if (WatchdogState.running) {
                    runOnUiThread(() -> startServiceAction(WatchdogService.ACTION_START));
                }
                return okJson();
            } catch (Throwable t) {
                Log.e(TAG, "disableKeepAlive failed: " + t);
                return errorJson("关闭失败");
            }
        }

        private void openBatteryOptimizationDialog() {
            try {
                Intent intent = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                        Uri.parse("package:" + getPackageName()));
                startActivity(intent);
            } catch (Throwable t) {
                Log.w(TAG, "request ignore battery optimizations failed: " + t);
                openBatteryOptimizationList();
            }
        }

        private void openBatteryOptimizationList() {
            try {
                startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
            } catch (Throwable t2) {
                try {
                    startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                            Uri.parse("package:" + getPackageName())));
                } catch (Throwable t3) {
                    Toast.makeText(MainActivity.this, "无法打开系统设置", Toast.LENGTH_SHORT).show();
                }
            }
        }

        @JavascriptInterface
        public String openNotificationSettings() {
            runOnUiThread(() -> {
                try {
                    boolean appAllowed = WatchdogService.areAppNotificationsAllowed(MainActivity.this);
                    String degradedChannel =
                            WatchdogService.firstDegradedNotificationChannel(MainActivity.this);
                    if (appAllowed && !degradedChannel.isEmpty()
                            && Build.VERSION.SDK_INT >= 26) {
                        Intent channelIntent =
                                new Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS);
                        channelIntent.putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName());
                        channelIntent.putExtra(Settings.EXTRA_CHANNEL_ID, degradedChannel);
                        startActivity(channelIntent);
                        return;
                    }
                    Intent i = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
                    i.putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName());
                    startActivity(i);
                } catch (Throwable t) {
                    try {
                        startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                                Uri.parse("package:" + getPackageName())));
                    } catch (Throwable t2) {
                        Toast.makeText(MainActivity.this, "无法打开通知设置", Toast.LENGTH_SHORT).show();
                    }
                }
            });
            return okJson();
        }
    }
}