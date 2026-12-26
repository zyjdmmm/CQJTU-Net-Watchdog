package com.cqjtu.campusnet;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** In-process state shared between the foreground service and the WebView UI bridge. */
public final class WatchdogState {
    public static volatile boolean running = false;
    public static volatile String state = "stopped";
    public static volatile String text = "已停止";
    public static volatile String detail = "看门狗未运行";
    public static volatile boolean wifiConnected = false;
    public static volatile String ip = "";
    public static volatile String lastCheck = "--";
    public static volatile String lastRecover = "--";
    // Set when a scheduled 5s check arrives much later than expected, which means
    // the OEM (e.g. ColorOS OplusHansManager LcdOff freeze) froze the process.
    public static volatile boolean backgroundLimited = false;
    public static volatile long backgroundLimitedSeconds = 0L;

    private WatchdogState() {}

    public static synchronized void update(String state, String text, String detail, boolean wifi, String ip) {
        WatchdogState.state = state;
        WatchdogState.text = text;
        WatchdogState.detail = detail;
        WatchdogState.wifiConnected = wifi;
        WatchdogState.ip = ip == null ? "" : ip;
        WatchdogState.lastCheck = now();
    }

    public static synchronized void setRecoverResult(String result) {
        WatchdogState.lastRecover = now() + " " + result;
    }

    public static synchronized void setBackgroundLimited(long gapSeconds) {
        backgroundLimited = true;
        if (gapSeconds > backgroundLimitedSeconds) {
            backgroundLimitedSeconds = gapSeconds;
        }
    }

    public static synchronized void clearBackgroundLimited() {
        backgroundLimited = false;
        backgroundLimitedSeconds = 0L;
    }

    public static synchronized void setStopped() {
        running = false;
        state = "stopped";
        text = "已停止";
        detail = "看门狗未运行";
        wifiConnected = false;
        ip = "";
    }

    private static String now() {
        return new SimpleDateFormat("HH:mm:ss", Locale.US).format(new Date());
    }
}