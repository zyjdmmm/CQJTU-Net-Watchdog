package com.cqjtu.campusnet;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.Color;
import android.net.ConnectivityManager;
import android.net.Network;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/**
 * Foreground watchdog service.
 *
 * Every 5 seconds it checks real baidu reachability through the active Wi-Fi
 * network. When baidu is unreachable it performs the exact working portal flow:
 *   HTTP logout (real endpoint) -> HTTP login (with AC context + phone Wi-Fi IP)
 *   -> poll baidu for up to 25 seconds; only real baidu success counts.
 */
public class WatchdogService extends Service {
    private static final String TAG = "CampusNetWatchdog";
    public static final String ACTION_START = "com.cqjtu.campusnet.action.START";
    public static final String ACTION_STOP = "com.cqjtu.campusnet.action.STOP";
    public static final String ACTION_RECONNECT = "com.cqjtu.campusnet.action.RECONNECT";
    public static final String CHANNEL_ID = "campusnet_watchdog";
    public static final String ALERT_CHANNEL_ID = "campusnet_watchdog_alerts";
    public static final int NOTIFICATION_ID = 1001;
    public static final int ALERT_NOTIFICATION_ID = 1002;
    private static final long CHECK_INTERVAL_SECONDS = 5L;
    private static final long LOGIN_VERIFY_TIMEOUT_MS = 25000L;

    private ScheduledExecutorService executor;
    private ConnectivityManager connectivityManager;
    private NotificationManager notificationManager;
    private volatile boolean stopping = false;
    private volatile boolean outageAlertShown = false;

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
        Log.i(TAG, "service created");

        executor = Executors.newSingleThreadScheduledExecutor(r -> {
            Thread t = new Thread(r, "campusnet-watchdog");
            t.setDaemon(true);
            return t;
        });
        executor.scheduleWithFixedDelay(this::checkOnce, 0L, CHECK_INTERVAL_SECONDS, TimeUnit.SECONDS);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent != null ? intent.getAction() : ACTION_START;
        if (ACTION_STOP.equals(action)) {
            Log.i(TAG, "stop action received");
            stopWatchdog();
            return START_NOT_STICKY;
        }
        if (ACTION_RECONNECT.equals(action)) {
            Log.i(TAG, "manual reconnect action received");
            if (executor != null && !executor.isShutdown()) {
                executor.execute(this::manualRecover);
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
        if (executor != null) {
            executor.shutdownNow();
        }
        Log.i(TAG, "service destroyed");
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private void stopWatchdog() {
        stopping = true;
        AppConfig.setWantRunning(this, false);
        if (executor != null) {
            executor.shutdownNow();
        }
        WatchdogState.setStopped();
        try {
            if (Build.VERSION.SDK_INT >= 24) {
                stopForeground(STOP_FOREGROUND_REMOVE);
            } else {
                stopForeground(true);
            }
        } catch (Throwable ignored) {}
        stopSelf();
    }

    private void createNotificationChannel() {
        try {
            NotificationChannel channel = new NotificationChannel(
                    CHANNEL_ID, "重庆交通大学网络看门狗状态", NotificationManager.IMPORTANCE_LOW);
            channel.setDescription("常驻显示当前网络状态，并在断线时自动恢复");
            channel.setShowBadge(false);
            channel.enableVibration(false);
            channel.setSound(null, null);
            notificationManager.createNotificationChannel(channel);

            NotificationChannel alerts = new NotificationChannel(
                    ALERT_CHANNEL_ID, "断线与恢复通知", NotificationManager.IMPORTANCE_HIGH);
            alerts.setDescription("网络断开或自动重连成功时弹出通知");
            alerts.setShowBadge(true);
            alerts.enableVibration(true);
            alerts.setVibrationPattern(new long[] {0L, 120L});
            notificationManager.createNotificationChannel(alerts);
        } catch (Throwable t) {
            Log.w(TAG, "createChannel failed: " + t);
        }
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

        Intent reconnectIntent = new Intent(this, WatchdogService.class).setAction(ACTION_RECONNECT);
        PendingIntent reconnectPi = PendingIntent.getService(this, 2, reconnectIntent, piFlags);

        Intent stopIntent = new Intent(this, WatchdogService.class).setAction(ACTION_STOP);
        PendingIntent stopPi = PendingIntent.getService(this, 3, stopIntent, piFlags);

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
                .addAction(R.drawable.ic_stat_recovering, "立即重连", reconnectPi)
                .addAction(R.drawable.ic_stat_offline, "停止", stopPi);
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
        if (stopping || !WatchdogState.running) return;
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

    private void checkOnce() {
        if (stopping || !WatchdogState.running) return;
        if (!AppConfig.isConfigured(this)) {
            updateState("offline", "未配置账号", "请先在“账号设置”中填写账号密码并保存", false, "");
            Log.i(TAG, "account not configured; waiting for settings");
            return;
        }
        try {
            Network wifi = NetworkHelper.getWifiNetwork(connectivityManager);
            if (wifi == null) {
                updateState("offline", "未连接 Wi-Fi",
                        "请先连接校园网 Wi-Fi（" + AppConfig.WIFI_HINT + "）", false, "");
                Log.i(TAG, "wifi not connected");
                return;
            }
            String ip = NetworkHelper.getWifiIp(connectivityManager, wifi, this);
            boolean online = PortalClient.isBaiduReachable(wifi);
            if (online) {
                updateState("online", "在线", "百度可达，网络正常", true, ip);
                Log.i(TAG, "network ONLINE ip=" + ip);
                return;
            }
            Log.i(TAG, "network OFFLINE ip=" + ip + "; starting recovery");
            updateState("recovering", "正在恢复", "检测到断线，正在注销并登录...", true, ip);
            doRecover(wifi, ip);
        } catch (Throwable t) {
            Log.e(TAG, "check failed: " + t, t);
            updateState("offline", "检测异常", "看门狗遇到异常，将自动重试", false, "");
        }
    }

    private void manualRecover() {
        if (stopping || !WatchdogState.running) return;
        try {
            Network wifi = NetworkHelper.getWifiNetwork(connectivityManager);
            if (wifi == null) {
                updateState("offline", "未连接 Wi-Fi",
                        "请先连接校园网 Wi-Fi（" + AppConfig.WIFI_HINT + "）", false, "");
                Log.i(TAG, "manual recovery skipped: wifi not connected");
                return;
            }
            String ip = NetworkHelper.getWifiIp(connectivityManager, wifi, this);
            if (PortalClient.isBaiduReachable(wifi)) {
                updateState("online", "在线", "网络正常，无需重连", true, ip);
                Log.i(TAG, "manual recovery skipped: already online");
                return;
            }
            Log.i(TAG, "manual recovery start ip=" + ip);
            updateState("recovering", "正在恢复", "手动重连：正在注销并重新登录...", true, ip);
            doRecover(wifi, ip);
        } catch (Throwable t) {
            Log.e(TAG, "manual recovery failed: " + t, t);
            updateState("offline", "恢复失败", "手动重连出现异常，将自动重试", false, "");
        }
    }

    private void doRecover(Network wifi, String ip) {
        long begin = System.currentTimeMillis();
        if (ip == null || ip.isEmpty()) {
            ip = NetworkHelper.getWifiIp(connectivityManager, wifi, this);
        }
        if (ip == null || ip.isEmpty()) {
            WatchdogState.setRecoverResult("失败");
            updateState("offline", "无法获取 Wi-Fi IP", "等待 DHCP 分配地址后自动重试", true, "");
            Log.w(TAG, "recovery aborted: no wifi ip");
            return;
        }

        AppConfig.Settings settings = AppConfig.load(this);
        Log.i(TAG, "recovery start: HTTP logout -> HTTP login ip=" + ip + " ac=" + settings.acIp + " isp=" + settings.isp);
        PortalClient.logout(ip, wifi);
        if (!sleepQuiet(400)) return;
        if (stopping || !WatchdogState.running) return;

        PortalClient.HttpResult loginResult = PortalClient.login(settings, ip, wifi);
        if (loginResult.status == 0) {
            Log.w(TAG, "login transport error: " + PortalClient.summary(loginResult.body));
        }

        long deadline = System.currentTimeMillis() + LOGIN_VERIFY_TIMEOUT_MS;
        while (System.currentTimeMillis() < deadline) {
            if (stopping || !WatchdogState.running) return;
            if (PortalClient.isBaiduReachable(wifi)) {
                if (stopping || !WatchdogState.running) return;
                long sec = Math.max(1L, (System.currentTimeMillis() - begin) / 1000L);
                WatchdogState.setRecoverResult("成功");
                updateState("online", "在线", "已自动重连，百度可达（约 " + sec + " 秒）", true, ip);
                Log.i(TAG, "recovery SUCCESS in " + sec + "s");
                return;
            }
            if (!sleepQuiet(1200)) return;
        }

        if (stopping || !WatchdogState.running) return;
        WatchdogState.setRecoverResult("失败");
        updateState("offline", "恢复失败",
                "已尝试注销和登录，但百度仍不可达；稍后自动重试，也可打开门户手动登录", true, ip);
        Log.w(TAG, "recovery FAILED: baidu still unreachable");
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