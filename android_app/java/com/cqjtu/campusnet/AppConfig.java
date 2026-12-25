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
    public static final String DEFAULT_AC_IP = "172.30.20.254";
    public static final String DEFAULT_AC_NAME = "Ruijie_Ac_e7b008";

    public static final String PORTAL_HOST = "172.19.7.17";
    public static final String PORTAL_URL = "http://172.19.7.17/";
    public static final String LOGIN_ENDPOINT = "http://172.19.7.17:801/eportal/portal/login";
    public static final String LOGOUT_ENDPOINT = "http://172.19.7.17:801/eportal/portal/logout";
    public static final String BAIDU_URL = "https://www.baidu.com/";
    public static final String WIFI_HINT = "cqjtu-wlan";

    private AppConfig() {}

    public static class Settings {
        public String account;
        public String password;
        public String isp;
        public String acIp;
        public String acName;
    }

    public static Settings load(Context ctx) {
        SharedPreferences sp = ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        Settings s = new Settings();
        String acc = sp.getString("account", "");
        s.account = acc == null ? "" : acc.trim();
        String pwd = sp.getString("password", "");
        s.password = pwd == null ? "" : pwd;
        s.isp = normalizeIsp(sp.getString("isp", DEFAULT_ISP));
        String acIp = sp.getString("ac_ip", DEFAULT_AC_IP);
        s.acIp = trimToDefault(acIp, DEFAULT_AC_IP);
        String acName = sp.getString("ac_name", DEFAULT_AC_NAME);
        s.acName = trimToDefault(acName, DEFAULT_AC_NAME);
        return s;
    }

    public static void save(Context ctx, String account, String password, String isp, String acIp, String acName) {
        SharedPreferences sp = ctx.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        SharedPreferences.Editor e = sp.edit();
        e.putString("account", account == null ? "" : account.trim());
        e.putString("password", password == null ? "" : password);
        e.putString("isp", normalizeIsp(isp));
        e.putString("ac_ip", trimToDefault(acIp, DEFAULT_AC_IP));
        e.putString("ac_name", trimToDefault(acName, DEFAULT_AC_NAME));
        e.putBoolean("configured", true);
        e.apply();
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

    private static String trimToDefault(String v, String def) {
        if (v == null) return def;
        String t = v.trim();
        return t.isEmpty() ? def : t;
    }
}