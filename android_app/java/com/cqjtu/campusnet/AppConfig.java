package com.cqjtu.campusnet;

import android.content.Context;
import android.content.SharedPreferences;

/**
 * Local account and portal settings stored in the app-private SharedPreferences.
 * Published builds contain NO default account or password; the user enters them.
 */
public final class AppConfig {
    public static final String PREFS = "campus_settings";
    public static final String DEFAULT_ACCOUNT = "";
    public static final String DEFAULT_PASSWORD = "";
    public static final String DEFAULT_ISP = "telecom";
    // No hardcoded AC: empty means auto-extract from the portal redirect/body.
    public static final String DEFAULT_AC_IP = "";
    public static final String DEFAULT_AC_NAME = "";

    public static final String PORTAL_HOST = "172.19.7.17";
    public static final String PORTAL_URL = "http://172.19.7.17/";
    public static final String LOGIN_ENDPOINT = "http://172.19.7.17:801/eportal/portal/login";
    public static final String LOGOUT_ENDPOINT = "http://172.19.7.17:801/eportal/portal/logout";
    public static final String BAIDU_URL = "https://www.baidu.com/";
    public static final String WIFI_HINT = "cqjtu-wlan";
    public static final String PROJECT_URL = "https://github.com/zyjdmmm/CQJTU-Net-Watchdog";

    private AppConfig() {}

    public static class Settings {
        public String account;
        public String password;
        public String isp;
        public String acIp;
        public String acName;
        public boolean logDisconnects;
    }

    public static Settings load(Context ctx) {
        SharedPreferences sp = ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        Settings s = new Settings();
        String acc = sp.getString("account", "");
        s.account = acc == null ? "" : acc.trim();
        String pwd = sp.getString("password", "");
        s.password = pwd == null ? "" : pwd;
        s.isp = normalizeIsp(sp.getString("isp", DEFAULT_ISP));
        String acIp = sp.getString("ac_ip", "");
        s.acIp = acIp == null ? "" : acIp.trim();
        String acName = sp.getString("ac_name", "");
        s.acName = acName == null ? "" : acName.trim();
        s.logDisconnects = true;
        return s;
    }

    public static void save(Context ctx, String account, String password, String isp, String acIp, String acName) {
        boolean logDisconnects = load(ctx).logDisconnects;
        save(ctx, account, password, isp, acIp, acName, logDisconnects);
    }

    public static void save(Context ctx, String account, String password, String isp,
                            String acIp, String acName, boolean logDisconnects) {
        SharedPreferences sp = ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        SharedPreferences.Editor e = sp.edit();
        e.putString("account", account == null ? "" : account.trim());
        e.putString("password", password == null ? "" : password);
        e.putString("isp", normalizeIsp(isp));
        e.putString("ac_ip", acIp == null ? "" : acIp.trim());
        e.putString("ac_name", acName == null ? "" : acName.trim());
        e.putBoolean("log_disconnects", true);
        e.putBoolean("configured", true);
        e.apply();
    }

    /** Remember an explicit user action (stop or manual portal logout) so the
     *  watchdog does not record the following offline state as an operator kick. */
    public static void markManualDisconnect(Context ctx, String reason) {
        ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit()
                .putLong("manual_disconnect_ts", System.currentTimeMillis())
                .putString("manual_disconnect_reason", reason == null ? "" : reason)
                .apply();
    }

    public static boolean manualDisconnectRecent(Context ctx, long maxAgeMs) {
        long ts = ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .getLong("manual_disconnect_ts", 0L);
        if (ts <= 0L) return false;
        long age = System.currentTimeMillis() - ts;
        return age >= 0L && age <= maxAgeMs;
    }

    public static boolean isConfigured(Context ctx) {
        SharedPreferences sp = ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        if (!sp.getBoolean("configured", false)) return false;
        String acc = sp.getString("account", "");
        String pwd = sp.getString("password", "");
        return acc != null && !acc.trim().isEmpty() && pwd != null && !pwd.isEmpty();
    }

    public static boolean wantRunning(Context ctx) {
        return ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .getBoolean("want_running", false);
    }

    public static void setWantRunning(Context ctx, boolean value) {
        ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit().putBoolean("want_running", value).apply();
    }

    /** User-controlled keep-alive switch. Defaults to true so upgraded installs with
     *  an existing battery exemption stay enabled; effective only when the system
     *  battery optimization exemption is also granted. */
    public static boolean isKeepAliveEnabled(Context ctx) {
        return ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .getBoolean("keep_alive_enabled", true);
    }

    public static void setKeepAliveEnabled(Context ctx, boolean value) {
        ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit().putBoolean("keep_alive_enabled", value).apply();
    }

    public static String normalizeIsp(String isp) {
        if (isp == null) return DEFAULT_ISP;
        String v = isp.trim().toLowerCase();
        while (v.startsWith("@")) v = v.substring(1);
        if (v.equals("telecom") || v.equals("ct") || v.equals("电信")) return "telecom";
        if (v.equals("cmcc") || v.equals("移动")) return "cmcc";
        if (v.equals("unicom") || v.equals("cu") || v.equals("联通")) return "unicom";
        if (v.equals("campus") || v.equals("none") || v.equals("default")
                || v.equals("校园网") || v.equals("无后缀")) return "campus";
        return DEFAULT_ISP;
    }

    }