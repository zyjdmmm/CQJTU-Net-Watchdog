package com.cqjtu.campusnet;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.NotificationManager;
import android.content.Intent;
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
        // restarts the foreground service if the system had killed it.
        if (AppConfig.isConfigured(this) && AppConfig.wantRunning(this) && !WatchdogState.running) {
            startServiceAction(WatchdogService.ACTION_START);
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
                o.put("configured", AppConfig.isConfigured(MainActivity.this));
                return o.toString();
            } catch (Throwable t) {
                Log.e(TAG, "getSettings failed: " + t);
                return "{}";
            }
        }

        @JavascriptInterface
        public String saveSettings(String account, String password, String isp, String acIp, String acName) {
            try {
                String acc = account == null ? "" : account.trim();
                String pwd = password == null ? "" : password;
                if (acc.isEmpty()) return errorJson("账号不能为空");
                if (pwd.isEmpty()) return errorJson("密码不能为空");
                String normalizedIsp = AppConfig.normalizeIsp(isp);
                String normalizedAcIp = acIp == null || acIp.trim().isEmpty() ? AppConfig.DEFAULT_AC_IP : acIp.trim();
                String normalizedAcName = acName == null || acName.trim().isEmpty() ? AppConfig.DEFAULT_AC_NAME : acName.trim();
                AppConfig.save(MainActivity.this, acc, pwd, normalizedIsp, normalizedAcIp, normalizedAcName);
                Log.i(TAG, "settings saved isp=" + normalizedIsp + " ac_ip=" + normalizedAcIp);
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

                boolean notifications = true;
                try {
                    NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
                    notifications = nm == null || nm.areNotificationsEnabled();
                } catch (Throwable ignored) {}
                o.put("notificationEnabled", notifications);

                boolean batteryIgnored = false;
                try {
                    PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
                    batteryIgnored = pm != null && pm.isIgnoringBatteryOptimizations(getPackageName());
                } catch (Throwable ignored) {}
                o.put("batteryIgnored", batteryIgnored);
                o.put("version", "2.0");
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
        public String openBatterySettings() {
            runOnUiThread(() -> {
                Intent intent = null;
                try {
                    PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
                    boolean ignored = pm != null && pm.isIgnoringBatteryOptimizations(getPackageName());
                    if (!ignored) {
                        intent = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                                Uri.parse("package:" + getPackageName()));
                    } else {
                        intent = new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS);
                    }
                    startActivity(intent);
                } catch (Throwable t) {
                    Log.w(TAG, "battery settings intent failed: " + t);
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
            });
            return okJson();
        }

        @JavascriptInterface
        public String openNotificationSettings() {
            runOnUiThread(() -> {
                try {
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