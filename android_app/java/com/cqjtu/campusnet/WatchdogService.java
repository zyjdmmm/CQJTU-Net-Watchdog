package com.cqjtu.campusnet;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.graphics.Color;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.util.Log;

import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/**
 * Foreground watchdog service.
 *
 * Every 5 seconds it checks real baidu reachability through the active Wi-Fi
 * network. When baidu is unreachable it probes dynamic AC context, queries
 * /drcom/chkstatus, logs out first only for a fake-online session or a login
 * conflict, then tries dynamic AC candidates and verifies real baidu access.
 */
public class WatchdogService extends Service {
    private static final String TAG = "CampusNetWatchdog";
    public static final String ACTION_START = "com.cqjtu.campusnet.action.START";
    public static final String ACTION_RECONNECT = "com.cqjtu.campusnet.action.RECONNECT";
    public static final String CHANNEL_ID = "campusnet_watchdog_status_v2";
    public static final String LEGACY_CHANNEL_ID = "campusnet_watchdog";
    public static final String ALERT_CHANNEL_ID = "campusnet_watchdog_alerts";
    public static final int NOTIFICATION_ID = 1001;
    public static final int ALERT_NOTIFICATION_ID = 1002;
    private static final long CHECK_INTERVAL_SECONDS = 5L;
    private static final long LOGIN_VERIFY_TIMEOUT_MS = 25000L;

    private ScheduledExecutorService executor;
    private ConnectivityManager connectivityManager;
    private NotificationManager notificationManager;
    private ConnectivityManager.NetworkCallback wifiNetworkCallback;
    private BroadcastReceiver screenReceiver;
    private PowerManager.WakeLock wakeLock;
    private WifiManager.WifiLock wifiLock;
    private volatile boolean stopping = false;
    private volatile boolean screenPaused = false;
    private volatile boolean outageAlertShown = false;
    private volatile boolean lastWifiValidated = false;
    private volatile boolean wasOnline = false;
    private volatile boolean outageDisconnectHandled = false;

    @Override
    public void onCreate() {
        super.onCreate();
        connectivityManager = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
        notificationManager = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        createNotificationChannel();

        WatchdogState.running = true;
        WatchdogState.lastRecover = "--";
        WatchdogState.update("starting", "启动中", "正在启动看门狗...", false, "");
        startForegroundCompat(buildNotification());
        registerScreenReceiver();
        executor = Executors.newSingleThreadScheduledExecutor(r -> {
            Thread t = new Thread(r, "campusnet-watchdog");
            t.setDaemon(true);
            return t;
        });
        registerWifiCallback();
        if (isScreenInteractive()) {
            acquireKeepAliveLocks();
            Log.i(TAG, "service created; keep-alive locks acquired");
        } else {
            enterScreenPause();
        }
        executor.scheduleWithFixedDelay(this::runScheduledCheck, 0L, CHECK_INTERVAL_SECONDS, TimeUnit.SECONDS);
    }

    private void runScheduledCheck() {
        if (stopping || !WatchdogState.running) return;
        if (!isScreenInteractive()) {
            enterScreenPause();
            return;
        }
        if (screenPaused) resumeFromScreenPause();
        runTask(this::checkOnce);
    }

    private void runManualRecover() {
        runTask(this::manualRecover);
    }

    /** Runs a serialized task; all background network work is skipped while the screen is off. */
    private void runTask(Runnable task) {
        if (stopping || !WatchdogState.running) return;
        try {
            task.run();
        } catch (Throwable t) {
            Log.e(TAG, "scheduled check crashed: " + t, t);
        }
    }

    private boolean isScreenInteractive() {
        try {
            PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
            return pm == null || pm.isInteractive();
        } catch (Throwable t) {
            return true;
        }
    }

    private void registerScreenReceiver() {
        try {
            screenReceiver = new BroadcastReceiver() {
                @Override
                public void onReceive(Context context, Intent intent) {
                    String action = intent == null ? null : intent.getAction();
                    if (Intent.ACTION_SCREEN_OFF.equals(action)) {
                        enterScreenPause();
                    } else if (Intent.ACTION_SCREEN_ON.equals(action)) {
                        if (!WatchdogState.running) return;
                        resumeFromScreenPause();
                        triggerImmediateCheck("screen_on");
                    }
                }
            };
            IntentFilter filter = new IntentFilter();
            filter.addAction(Intent.ACTION_SCREEN_OFF);
            filter.addAction(Intent.ACTION_SCREEN_ON);
            if (Build.VERSION.SDK_INT >= 33) {
                registerReceiver(screenReceiver, filter, Context.RECEIVER_NOT_EXPORTED);
            } else {
                registerReceiver(screenReceiver, filter);
            }
        } catch (Throwable t) {
            screenReceiver = null;
            Log.w(TAG, "register screen receiver failed: " + t);
        }
    }

    private void unregisterScreenReceiver() {
        if (screenReceiver != null) {
            try {
                unregisterReceiver(screenReceiver);
            } catch (Throwable ignored) {}
            screenReceiver = null;
        }
    }

    /** Screen off: stop polling and release CPU/Wi-Fi keep-alive locks to save battery. */
    private void enterScreenPause() {
        if (stopping || !WatchdogState.running || screenPaused) return;
        screenPaused = true;
        releaseKeepAliveLocks();
        resetDisconnectTracking();
        outageAlertShown = false;
        WatchdogState.update("paused", "已暂停", "息屏省电中，点亮屏幕后自动恢复检测",
                WatchdogState.wifiConnected, WatchdogState.ip);
        try {
            if (notificationManager != null) {
                notificationManager.notify(NOTIFICATION_ID, buildNotification());
            }
        } catch (Throwable t) {
            Log.w(TAG, "pause notify failed: " + t);
        }
        Log.i(TAG, "screen off: polling paused; keep-alive locks released");
    }

    /** Screen on: reacquire keep-alive locks and let the next check resume silently. */
    private void resumeFromScreenPause() {
        if (stopping || !WatchdogState.running || !screenPaused) return;
        if (!isScreenInteractive()) return;
        screenPaused = false;
        acquireKeepAliveLocks();
        resetDisconnectTracking();
        WatchdogState.update("starting", "检测中", "屏幕已点亮，正在检测网络...",
                WatchdogState.wifiConnected, WatchdogState.ip);
        try {
            if (notificationManager != null) {
                notificationManager.notify(NOTIFICATION_ID, buildNotification());
            }
        } catch (Throwable t) {
            Log.w(TAG, "resume notify failed: " + t);
        }
        Log.i(TAG, "screen on: polling resumed");
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent != null ? intent.getAction() : ACTION_START;
        // The watchdog is always-on while the app is in use; any legacy stop
        // action is ignored and simply keeps the service alive.
        // Re-assert CPU/Wi-Fi keep-alive in case the service was restarted by the system.
        if (isScreenInteractive()) {
            if (screenPaused) resumeFromScreenPause();
            acquireKeepAliveLocks();
        } else {
            enterScreenPause();
        }
        if (ACTION_RECONNECT.equals(action)) {
            Log.i(TAG, "manual reconnect action received");
            if (executor != null && !executor.isShutdown()) {
                try {
                    executor.execute(this::runManualRecover);
                } catch (RejectedExecutionException ignored) {}
            }
            return START_STICKY;
        }
        if (intent == null) {
            Log.i(TAG, "service restarted with null intent");
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        stopping = true;
        WatchdogState.setStopped();
        unregisterWifiCallback();
        unregisterScreenReceiver();
        if (executor != null) {
            executor.shutdownNow();
        }
        releaseKeepAliveLocks();
        Log.i(TAG, "service destroyed");
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    /**
     * Hold a partial wake lock and a Wi-Fi lock while the watchdog is running.
     * Without these the CPU/Wi-Fi can sleep in the background even when the user
     * whitelists the app from battery optimization, so the 5-second poll freezes.
     */
    private boolean isKeepAliveActive() {
        if (!AppConfig.isKeepAliveEnabled(this)) return false;
        try {
            PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
            return pm == null || pm.isIgnoringBatteryOptimizations(getPackageName());
        } catch (Throwable t) {
            return false;
        }
    }

    private void acquireKeepAliveLocks() {
        if (!isKeepAliveActive()) {
            releaseKeepAliveLocks();
            Log.i(TAG, "keep-alive inactive; locks not held");
            return;
        }
        try {
            if (wakeLock == null) {
                PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
                if (pm != null) {
                    wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,
                            "CampusNetWatchdog:watchdog");
                    wakeLock.setReferenceCounted(false);
                }
            }
            if (wakeLock != null && !wakeLock.isHeld()) {
                wakeLock.acquire();
                Log.i(TAG, "partial wakelock acquired");
            }
        } catch (Throwable t) {
            Log.w(TAG, "acquire wakelock failed: " + t);
        }
        try {
            if (wifiLock == null) {
                WifiManager wm = (WifiManager) getApplicationContext()
                        .getSystemService(Context.WIFI_SERVICE);
                if (wm != null) {
                    int mode = Build.VERSION.SDK_INT >= 29
                            ? WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                            : WifiManager.WIFI_MODE_FULL_HIGH_PERF;
                    wifiLock = wm.createWifiLock(mode, "CampusNetWatchdog:wifi");
                    wifiLock.setReferenceCounted(false);
                }
            }
            if (wifiLock != null && !wifiLock.isHeld()) {
                wifiLock.acquire();
                Log.i(TAG, "wifi lock acquired");
            }
        } catch (Throwable t) {
            Log.w(TAG, "acquire wifi lock failed: " + t);
        }
    }

    private void releaseKeepAliveLocks() {
        try {
            if (wifiLock != null && wifiLock.isHeld()) {
                wifiLock.release();
                Log.i(TAG, "wifi lock released");
            }
        } catch (Throwable t) {
            Log.w(TAG, "release wifi lock failed: " + t);
        }
        try {
            if (wakeLock != null && wakeLock.isHeld()) {
                wakeLock.release();
                Log.i(TAG, "partial wakelock released");
            }
        } catch (Throwable t) {
            Log.w(TAG, "release wakelock failed: " + t);
        }
    }

    private void registerWifiCallback() {
        if (connectivityManager == null) return;
        try {
            NetworkRequest request = new NetworkRequest.Builder()
                    .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                    .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                    .build();
            wifiNetworkCallback = new ConnectivityManager.NetworkCallback() {
                @Override
                public void onAvailable(Network network) {
                    Log.i(TAG, "wifi callback: available");
                    triggerImmediateCheck("wifi_available");
                }

                @Override
                public void onLost(Network network) {
                    Log.i(TAG, "wifi callback: lost");
                    triggerImmediateCheck("wifi_lost");
                }

                @Override
                public void onUnavailable() {
                    Log.i(TAG, "wifi callback: unavailable");
                    triggerImmediateCheck("wifi_unavailable");
                }

                @Override
                public void onCapabilitiesChanged(Network network, NetworkCapabilities caps) {
                    boolean validated = caps != null
                            && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED);
                    if (validated != lastWifiValidated) {
                        lastWifiValidated = validated;
                        Log.i(TAG, "wifi callback: validated=" + validated);
                        triggerImmediateCheck(validated ? "wifi_validated" : "wifi_unvalidated");
                    }
                }
            };
            connectivityManager.registerNetworkCallback(request, wifiNetworkCallback);
            Log.i(TAG, "wifi network callback registered");
        } catch (Throwable t) {
            wifiNetworkCallback = null;
            Log.w(TAG, "register wifi callback failed: " + t);
        }
    }

    private void unregisterWifiCallback() {
        if (connectivityManager != null && wifiNetworkCallback != null) {
            try {
                connectivityManager.unregisterNetworkCallback(wifiNetworkCallback);
            } catch (Throwable ignored) {}
        }
        wifiNetworkCallback = null;
    }

    private void triggerImmediateCheck(String reason) {
        if (stopping || !WatchdogState.running) return;
        if (screenPaused && !isScreenInteractive()) return;
        final ScheduledExecutorService ex = executor;
        if (ex == null || ex.isShutdown()) return;
        try {
            ex.execute(() -> {
                Log.i(TAG, "network event check: " + reason);
                runScheduledCheck();
            });
        } catch (RejectedExecutionException ignored) {}
    }

    private void createNotificationChannel() {
        createNotificationChannels(notificationManager);
    }

    /** Creates the two channels and removes the old low-importance status channel. */
    static void createNotificationChannels(NotificationManager nm) {
        if (nm == null) return;
        try {
            // DEFAULT + silent keeps the foreground notification in the status bar.
            // Any user downgrade to "not important"/silent lowers the importance below
            // DEFAULT, which lets the app report the real notification state.
            NotificationChannel channel = new NotificationChannel(
                    CHANNEL_ID, "重庆交通大学网络看门狗状态",
                    NotificationManager.IMPORTANCE_DEFAULT);
            channel.setDescription("常驻显示当前网络状态，并在断线时自动恢复");
            channel.setShowBadge(false);
            channel.enableVibration(false);
            channel.enableLights(false);
            channel.setSound(null, null);
            nm.createNotificationChannel(channel);

            NotificationChannel alerts = new NotificationChannel(
                    ALERT_CHANNEL_ID, "断线与恢复通知", NotificationManager.IMPORTANCE_HIGH);
            alerts.setDescription("网络断开或自动重连成功时弹出通知");
            alerts.setShowBadge(true);
            alerts.enableVibration(true);
            alerts.setVibrationPattern(new long[] {0L, 120L});
            nm.createNotificationChannel(alerts);

            // v2.2 used IMPORTANCE_LOW for the status channel. Remove the stale
            // channel so upgraded installs get one clean, consistent channel.
            try {
                nm.deleteNotificationChannel(LEGACY_CHANNEL_ID);
            } catch (Throwable ignored) {}
        } catch (Throwable t) {
            Log.w(TAG, "createChannels failed: " + t);
        }
    }

    static void ensureNotificationChannels(Context ctx) {
        try {
            NotificationManager nm = (NotificationManager) ctx.getApplicationContext()
                    .getSystemService(Context.NOTIFICATION_SERVICE);
            createNotificationChannels(nm);
        } catch (Throwable t) {
            Log.w(TAG, "ensureNotificationChannels failed: " + t);
        }
    }

    static boolean areAppNotificationsAllowed(Context ctx) {
        try {
            if (Build.VERSION.SDK_INT >= 33
                    && ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                    != PackageManager.PERMISSION_GRANTED) {
                return false;
            }
            NotificationManager nm = (NotificationManager) ctx.getApplicationContext()
                    .getSystemService(Context.NOTIFICATION_SERVICE);
            return nm != null && nm.areNotificationsEnabled();
        } catch (Throwable t) {
            return false;
        }
    }

    /**
     * True only when app-level notifications are allowed AND both channels are at
     * least DEFAULT importance. A channel swiped to "not important"/silent or
     * turned off has importance LOW/MIN/NONE and is therefore treated as disabled.
     */
    static boolean areNotificationsReady(Context ctx) {
        try {
            if (!areAppNotificationsAllowed(ctx)) return false;
            if (Build.VERSION.SDK_INT >= 26) {
                NotificationManager nm = (NotificationManager) ctx.getApplicationContext()
                        .getSystemService(Context.NOTIFICATION_SERVICE);
                if (nm == null) return false;
                NotificationChannel status = nm.getNotificationChannel(CHANNEL_ID);
                if (status == null
                        || status.getImportance() < NotificationManager.IMPORTANCE_DEFAULT) {
                    return false;
                }
                NotificationChannel alerts = nm.getNotificationChannel(ALERT_CHANNEL_ID);
                if (alerts == null
                        || alerts.getImportance() < NotificationManager.IMPORTANCE_DEFAULT) {
                    return false;
                }
            }
            return true;
        } catch (Throwable t) {
            return false;
        }
    }

    /** Returns the first degraded channel id, or "" when both channels are acceptable. */
    static String firstDegradedNotificationChannel(Context ctx) {
        try {
            if (Build.VERSION.SDK_INT < 26) return "";
            NotificationManager nm = (NotificationManager) ctx.getApplicationContext()
                    .getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm == null) return "";
            NotificationChannel status = nm.getNotificationChannel(CHANNEL_ID);
            if (status != null
                    && status.getImportance() < NotificationManager.IMPORTANCE_DEFAULT) {
                return CHANNEL_ID;
            }
            NotificationChannel alerts = nm.getNotificationChannel(ALERT_CHANNEL_ID);
            if (alerts != null
                    && alerts.getImportance() < NotificationManager.IMPORTANCE_DEFAULT) {
                return ALERT_CHANNEL_ID;
            }
        } catch (Throwable ignored) {}
        return "";
    }

    private void sendAlertNotification(String title, String text, String state) {
        try {
            if (notificationManager == null) return;
            Intent openIntent = new Intent(this, MainActivity.class);
            openIntent.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            PendingIntent openPi = PendingIntent.getActivity(
                    this, 4, openIntent,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            Notification n = new Notification.Builder(this, ALERT_CHANNEL_ID)
                    .setSmallIcon(iconForState(state))
                    .setColor(colorForState(state))
                    .setContentTitle(title)
                    .setContentText(text)
                    .setStyle(new Notification.BigTextStyle().bigText(text))
                    .setAutoCancel(true)
                    .setTimeoutAfter(10000L)
                    .setCategory(Notification.CATEGORY_STATUS)
                    .setVisibility(Notification.VISIBILITY_PUBLIC)
                    .setContentIntent(openPi)
                    .build();
            notificationManager.notify(ALERT_NOTIFICATION_ID, n);
        } catch (Throwable t) {
            Log.w(TAG, "alert notify failed: " + t);
        }
    }

    private int iconForState(String state) {
        if ("online".equals(state)) return R.drawable.ic_stat_online;
        if ("recovering".equals(state)) return R.drawable.ic_stat_recovering;
        if ("offline".equals(state)) return R.drawable.ic_stat_offline;
        return R.drawable.ic_stat_starting;
    }

    private int colorForState(String state) {
        if ("online".equals(state)) return Color.parseColor("#22C55E");
        if ("recovering".equals(state)) return Color.parseColor("#F59E0B");
        if ("offline".equals(state)) return Color.parseColor("#EF4444");
        return Color.parseColor("#94A3B8");
    }

    private Notification buildNotification() {
        String state = WatchdogState.state;
        String title = "重庆交通大学网络看门狗 · " + WatchdogState.text;
        String detail = WatchdogState.detail == null || WatchdogState.detail.isEmpty()
                ? "正在监控校园网连接" : WatchdogState.detail;

        int piFlags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;

        Intent openIntent = new Intent(this, MainActivity.class);
        openIntent.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent openPi = PendingIntent.getActivity(this, 1, openIntent, piFlags);

        Intent reconnectIntent = new Intent(this, MainActivity.class);
        reconnectIntent.setAction(MainActivity.ACTION_OPEN_RECONNECT);
        reconnectIntent.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent reconnectPi = PendingIntent.getActivity(this, 2, reconnectIntent, piFlags);

        Notification.Builder b = new Notification.Builder(this, CHANNEL_ID)
                .setSmallIcon(iconForState(state))
                .setColor(colorForState(state))
                .setContentTitle(title)
                .setContentText(detail)
                .setStyle(new Notification.BigTextStyle().bigText(detail))
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setShowWhen(false)
                .setCategory(Notification.CATEGORY_SERVICE)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setContentIntent(openPi)
                .addAction(R.drawable.ic_stat_recovering, "立即重连", reconnectPi);
        return b.build();
    }

    private void startForegroundCompat(Notification notification) {
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(NOTIFICATION_ID, notification);
        }
    }

    private void updateState(String state, String text, String detail, boolean wifi, String ip) {
        if (stopping || !WatchdogState.running || screenPaused) return;
        if ("online".equals(state)) {
            wasOnline = true;
            outageDisconnectHandled = false;
        }
        WatchdogState.update(state, text, detail, wifi, ip);
        try {
            if (notificationManager != null) {
                notificationManager.notify(NOTIFICATION_ID, buildNotification());
            }
        } catch (Throwable t) {
            Log.w(TAG, "notify failed: " + t);
        }
        boolean down = ("recovering".equals(state) || "offline".equals(state))
                && !"未配置账号".equals(text);
        if (down && !outageAlertShown) {
            outageAlertShown = true;
            sendAlertNotification(
                    "网络已断开",
                    "检测到校园网断开，正在自动重连…",
                    state);
        } else if ("online".equals(state) && outageAlertShown) {
            outageAlertShown = false;
            sendAlertNotification(
                    "网络已恢复",
                    "校园网已重新连接，现在可以正常上网。",
                    "online");
        } else if ("online".equals(state)) {
            outageAlertShown = false;
        }
    }

    private void noteOfflineTransition(String ip) {
        if (wasOnline && !outageDisconnectHandled) {
            outageDisconnectHandled = true;
            if (AppConfig.manualDisconnectRecent(this, 180000L)) {
                Log.i(TAG, "offline after explicit user action; not recorded as operator disconnect");
            } else {
                if (DisconnectLog.appendOperatorDisconnect(this, ip)) {
                    Log.i(TAG, "operator disconnect event recorded ip=" + ip);
                }
            }
        }
        wasOnline = false;
    }

    private void resetDisconnectTracking() {
        wasOnline = false;
        outageDisconnectHandled = false;
    }

    private void checkOnce() {
        if (stopping || !WatchdogState.running || screenPaused) return;
        if (!isScreenInteractive()) {
            enterScreenPause();
            return;
        }
        if (!AppConfig.isConfigured(this)) {
            updateState("offline", "未配置账号", "请先在“账号设置”中填写账号密码并保存", false, "");
            Log.i(TAG, "account not configured; waiting for settings");
            return;
        }
        try {
            Network wifi = NetworkHelper.getWifiNetwork(connectivityManager);
            if (wifi == null) {
                // Physical Wi-Fi link gone (user turned Wi-Fi off / left AP):
                // never recorded as an operator-side disconnect.
                resetDisconnectTracking();
                updateState("offline", "未连接 Wi-Fi",
                        "请先连接校园网 Wi-Fi（" + AppConfig.WIFI_HINT + "）", false, "");
                Log.i(TAG, "wifi not connected");
                return;
            }
            String ip = NetworkHelper.getWifiIp(connectivityManager, wifi, this);
            boolean online = PortalClient.isOnline(wifi);
            if (online) {
                updateState("online", "在线", "网络连接正常", true, ip);
                Log.i(TAG, "network ONLINE ip=" + ip);
                return;
            }
            // Wi-Fi is still connected with a usable IP: an online -> offline
            // transition here is an operator-side disconnect.
            noteOfflineTransition(ip);
            Log.i(TAG, "network OFFLINE ip=" + ip + "; starting recovery");
            updateState("recovering", "正在恢复", "检测到断线，正在恢复登录...", true, ip);
            doRecover(wifi, ip);
        } catch (Throwable t) {
            Log.e(TAG, "check failed: " + t, t);
            updateState("offline", "检测异常", "看门狗遇到异常，将自动重试", false, "");
        }
    }

    private boolean waitForSchoolWifi(long timeoutMs) {
        long deadline = System.currentTimeMillis() + timeoutMs;
        while (true) {
            if (stopping || !WatchdogState.running) return false;
            if (screenPaused || !isScreenInteractive()) {
                enterScreenPause();
                return false;
            }
            Network wifi = NetworkHelper.getWifiNetwork(connectivityManager);
            if (wifi != null && SchoolWifiConnector.isConnectedToSchool(this, wifi)) {
                return true;
            }
            if (System.currentTimeMillis() >= deadline) return false;
            if (!sleepQuiet(500)) return false;
        }
    }

    private void manualRecover() {
        if (stopping || !WatchdogState.running || screenPaused) return;
        if (!isScreenInteractive()) {
            enterScreenPause();
            return;
        }
        try {
            Network wifi = NetworkHelper.getWifiNetwork(connectivityManager);
            if (wifi == null || !SchoolWifiConnector.isConnectedToSchool(this, wifi)) {
                resetDisconnectTracking();
                updateState("recovering", "正在切换校园网",
                        "正在切换到 " + AppConfig.WIFI_HINT + " 并连接...", false, "");
                Log.i(TAG, "manual recovery: waiting for school wifi " + AppConfig.WIFI_HINT);
                if (!waitForSchoolWifi(22000L)) {
                    Network now = NetworkHelper.getWifiNetwork(connectivityManager);
                    if (now == null) {
                        updateState("offline", "未连接 Wi-Fi",
                                "请打开 Wi-Fi 并保持在校园网覆盖范围内", false, "");
                    } else {
                        updateState("offline", "未连接校园网 Wi-Fi",
                                "当前网络不是 " + AppConfig.WIFI_HINT + "，请重试立即重连", false, "");
                    }
                    Log.i(TAG, "manual recovery aborted: school wifi not connected");
                    return;
                }
                resetDisconnectTracking();
                wifi = NetworkHelper.getWifiNetwork(connectivityManager);
                if (wifi == null) {
                    updateState("offline", "未连接 Wi-Fi",
                            "请打开 Wi-Fi 并保持在校园网覆盖范围内", false, "");
                    return;
                }
            }
            String ip = NetworkHelper.getWifiIp(connectivityManager, wifi, this);
            if (PortalClient.isOnline(wifi)) {
                updateState("online", "在线", "网络正常，无需重连", true, ip);
                Log.i(TAG, "manual recovery skipped: already online");
                return;
            }
            noteOfflineTransition(ip);
            Log.i(TAG, "manual recovery start ip=" + ip);
            updateState("recovering", "正在恢复", "手动重连：正在恢复登录...", true, ip);
            doRecover(wifi, ip);
        } catch (Throwable t) {
            Log.e(TAG, "manual recovery failed: " + t, t);
            updateState("offline", "恢复失败", "手动重连出现异常，将自动重试", false, "");
        }
    }

    private void recoverySuccess(long begin, String ip) {
        if (screenPaused || !isScreenInteractive()) return;
        long sec = Math.max(1L, (System.currentTimeMillis() - begin) / 1000L);
        WatchdogState.setRecoverResult("成功");
        updateState("online", "在线", "已自动重连，网络已恢复（约 " + sec + " 秒）", true, ip);
        Log.i(TAG, "recovery SUCCESS in " + sec + "s");
    }

    private void doRecover(Network wifi, String ip) {
        if (screenPaused || !isScreenInteractive()) {
            enterScreenPause();
            return;
        }
        long begin = System.currentTimeMillis();
        long deadline = begin + LOGIN_VERIFY_TIMEOUT_MS;
        AppConfig.Settings settings = AppConfig.load(this);

        PortalClient.ChkStatus chk = PortalClient.queryChkstatus(wifi);
        if (chk.parsed) {
            Log.i(TAG, "chkstatus: online=" + chk.online + " ip=" + (chk.ip.isEmpty() ? "-" : chk.ip)
                    + " account=" + maskAccount(chk.account));
        } else {
            Log.i(TAG, "chkstatus unavailable");
        }

        PortalClient.ProbeResult probe = PortalClient.probePortalContext(wifi);
        if (ip == null || ip.isEmpty()) ip = probe.context.userIp;
        if (ip == null || ip.isEmpty()) {
            WatchdogState.setRecoverResult("失败");
            updateState("offline", "无法获取本机 IP", "等待 Wi-Fi 或门户 wlanuserip 后自动重试", true, "");
            Log.w(TAG, "recovery aborted: no local ip or portal wlanuserip");
            return;
        }

        boolean loggedOut = false;
        boolean fakeOnline = chk.parsed && chk.online;
        if (fakeOnline) {
            Log.i(TAG, "portal reports ONLINE but internet unreachable -> fake session; logout first");
            PortalClient.logout(ip, wifi);
            loggedOut = true;
            if (!sleepQuiet(400)) return;
            if (stopping || !WatchdogState.running) return;
            probe = PortalClient.probePortalContext(wifi);
        } else {
            Log.i(TAG, "portal reports OFFLINE/unknown -> direct login without logout");
        }

        // Android phones are always Wi-Fi clients, so legacy Wi-Fi AC is the
        // allowed last fallback after manual -> dynamic -> empty candidates.
        java.util.List<String[]> candidates = PortalUrls.buildAcCandidates(
                settings.acIp, settings.acName,
                probe.context.acIp, probe.context.acName, true);
        StringBuilder candLog = new StringBuilder();
        for (int i = 0; i < candidates.size(); i++) {
            String[] c = candidates.get(i);
            if (i > 0) candLog.append(", ");
            candLog.append("#").append(i + 1).append("[").append(c[2])
                    .append(" ac_ip=").append(c[0].isEmpty() ? "(empty)" : c[0])
                    .append(" ac_name=").append(c[1].isEmpty() ? "(empty)" : c[1]).append("]");
        }
        Log.i(TAG, "recovery start: ip=" + ip + " isp=" + settings.isp
                + " ac_candidates=" + candLog);

        for (String[] candidate : candidates) {
            if (System.currentTimeMillis() >= deadline) break;
            if (stopping || !WatchdogState.running) return;
            if (screenPaused || !isScreenInteractive()) {
                enterScreenPause();
                return;
            }
            String acIp = candidate[0];
            String acName = candidate[1];
            String source = candidate[2];
            Log.i(TAG, "trying AC candidate source=" + source
                    + " ac_ip=" + (acIp.isEmpty() ? "(empty)" : acIp)
                    + " ac_name=" + (acName.isEmpty() ? "(empty)" : acName));
            PortalClient.HttpResult loginResult = PortalClient.login(settings, ip, wifi, acIp, acName);
            if (PortalClient.isConflict(loginResult) && !loggedOut) {
                Log.i(TAG, "session conflict detected -> logout once, retry same candidate");
                PortalClient.logout(ip, wifi);
                loggedOut = true;
                if (!sleepQuiet(400)) return;
                loginResult = PortalClient.login(settings, ip, wifi, acIp, acName);
            }
            if (loginResult.status == 0) {
                Log.w(TAG, "login transport error: " + PortalClient.summary(loginResult.body));
            }
            int resultCode = PortalClient.resultCode(loginResult.body);
            long verifyFor = Math.min(resultCode == 1 ? 4500L : 1000L,
                    Math.max(500L, deadline - System.currentTimeMillis()));
            if (PortalClient.verifyOnlineAfterLogin(wifi, verifyFor)) {
                recoverySuccess(begin, ip);
                return;
            }
        }

        if (stopping || !WatchdogState.running || screenPaused) return;
        if (!isScreenInteractive()) {
            enterScreenPause();
            return;
        }
        if (PortalClient.isOnline(wifi)) {
            recoverySuccess(begin, ip);
            return;
        }
        WatchdogState.setRecoverResult("失败");
        updateState("offline", "恢复失败",
                "已尝试登录，但网络仍不可达；稍后自动重试，也可打开门户手动登录", true, ip);
        Log.w(TAG, "recovery FAILED: network still unreachable");
    }

    private static String maskAccount(String account) {
        if (account == null || account.isEmpty()) return "-";
        int at = account.indexOf('@');
        if (at > 4) return account.substring(0, 4) + "***" + account.substring(at);
        if (at >= 0) return "***" + account.substring(at);
        return account.length() > 4 ? account.substring(0, 4) + "***" : "***";
    }

    private boolean sleepQuiet(long ms) {
        try {
            Thread.sleep(ms);
            return true;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return false;
        }
    }
}