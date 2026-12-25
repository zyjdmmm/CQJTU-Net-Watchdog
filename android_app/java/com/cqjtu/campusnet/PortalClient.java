package com.cqjtu.campusnet;

import android.net.Network;
import android.os.Build;
import android.util.Log;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.CookieHandler;
import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLConnection;
import java.util.Locale;

/**
 * Executes the working portal HTTP flow on the active Wi-Fi network:
 *   real logout endpoint -> real login endpoint (with AC context) -> verify baidu.
 * Only wlan_user_ip differs per device; it comes from the phone's current Wi-Fi address.
 */
public final class PortalClient {
    private static final String TAG = "CampusNetWatchdog";

    private PortalClient() {}

    static {
        try {
            CookieHandler.setDefault(new CookieManager(null, CookiePolicy.ACCEPT_ALL));
        } catch (Throwable t) {
            Log.w(TAG, "cookie manager init failed: " + t);
        }
    }

    public static class HttpResult {
        public final int status;
        public final String body;
        public HttpResult(int status, String body) {
            this.status = status;
            this.body = body == null ? "" : body;
        }
    }

    public static String manualPageUrl(AppConfig.Settings s, String ip) {
        return PortalUrls.manualPageUrl(ip, s.acIp, s.acName);
    }

    public static String buildLogoutUrl(String ip) {
        return PortalUrls.buildLogoutUrl(ip);
    }

    public static String buildLoginUrl(AppConfig.Settings s, String ip) {
        return PortalUrls.buildLoginUrl(s.account, s.password, s.isp, s.acIp, s.acName, ip);
    }

    public static String redactUrl(String url) {
        return PortalUrls.redactUrl(url);
    }

    public static String summary(String body) {
        if (body == null) return "";
        String text = body;
        String lower = text.toLowerCase(Locale.US);
        String result = "";
        int r = lower.indexOf("\"result\"");
        if (r >= 0) {
            int colon = lower.indexOf(':', r);
            if (colon >= 0) {
                int end = colon + 1;
                while (end < text.length() && " \t\r\n\"'".indexOf(text.charAt(end)) >= 0) end++;
                int start = end;
                while (end < text.length() && ",}\r\n ".indexOf(text.charAt(end)) < 0) end++;
                if (end > start) result = "result=" + text.substring(start, end);
            }
        }
        String msg = "";
        int m = lower.indexOf("\"msg\"");
        if (m >= 0) {
            int colon = text.indexOf(':', m);
            if (colon >= 0) {
                int q1 = text.indexOf('"', colon + 1);
                if (q1 >= 0) {
                    int q2 = text.indexOf('"', q1 + 1);
                    if (q2 > q1) msg = " msg=" + text.substring(q1 + 1, Math.min(q2, q1 + 81));
                }
            }
        }
        String combined = (result + msg).trim();
        if (combined.isEmpty()) {
            combined = "body=" + text.substring(0, Math.min(160, text.length())).replace('\n', ' ');
        }
        StringBuilder ascii = new StringBuilder();
        for (int i = 0; i < combined.length(); i++) {
            char c = combined.charAt(i);
            ascii.append(c >= 0x20 && c <= 0x7e ? c : '?');
        }
        return ascii.toString();
    }

    private static String readLimited(InputStream in, int limit) throws Exception {
        if (in == null) return "";
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[2048];
        int total = 0;
        int n;
        while ((n = in.read(buf)) > 0 && total < limit) {
            int take = Math.min(n, limit - total);
            out.write(buf, 0, take);
            total += take;
        }
        return new String(out.toByteArray(), "UTF-8");
    }

    public static HttpResult httpGet(String url, Network wifi, String referer, int connectMs, int readMs) {
        HttpURLConnection conn = null;
        try {
            URL u = new URL(url);
            URLConnection raw;
            if (wifi != null && Build.VERSION.SDK_INT >= 23) {
                raw = wifi.openConnection(u);
            } else {
                raw = u.openConnection();
            }
            conn = (HttpURLConnection) raw;
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(connectMs);
            conn.setReadTimeout(readMs);
            conn.setInstanceFollowRedirects(true);
            conn.setUseCaches(false);
            conn.setRequestProperty("User-Agent", PortalUrls.BROWSER_UA);
            conn.setRequestProperty("Accept", "*/*");
            conn.setRequestProperty("Accept-Language", "zh-CN,zh;q=0.9");
            // Keep the response body plain so the baidu.com marker check never sees gzip bytes.
            conn.setRequestProperty("Accept-Encoding", "identity");
            conn.setRequestProperty("Connection", "close");
            if (referer != null && !referer.isEmpty()) {
                conn.setRequestProperty("Referer", referer);
            }
            int code = conn.getResponseCode();
            InputStream is;
            if (code >= 400) {
                is = conn.getErrorStream();
            } else {
                is = conn.getInputStream();
            }
            String body = readLimited(is, 16384);
            if (is != null) {
                try { is.close(); } catch (Throwable ignored) {}
            }
            return new HttpResult(code, body);
        } catch (Throwable t) {
            return new HttpResult(0, "ERR:" + t.getClass().getSimpleName() + ":" + t.getMessage());
        } finally {
            if (conn != null) {
                try { conn.disconnect(); } catch (Throwable ignored) {}
            }
        }
    }

    public static boolean isBaiduReachable(Network wifi) {
        HttpResult r = httpGet(AppConfig.BAIDU_URL, wifi, null, 4000, 5000);
        if (r.status != 200) return false;
        return r.body.toLowerCase(Locale.US).contains("baidu");
    }

    public static boolean logout(String ip, Network wifi) {
        HttpResult r = httpGet(buildLogoutUrl(ip), wifi, AppConfig.PORTAL_URL, 6000, 7000);
        Log.i(TAG, "HTTP logout result: http=" + r.status + " " + summary(r.body));
        return r.status == 200;
    }

    public static HttpResult login(AppConfig.Settings s, String ip, Network wifi) {
        String url = buildLoginUrl(s, ip);
        Log.i(TAG, "HTTP login request: " + redactUrl(url));
        HttpResult r = httpGet(url, wifi, manualPageUrl(s, ip), 7000, 9000);
        Log.i(TAG, "HTTP login result: http=" + r.status + " " + summary(r.body));
        return r;
    }
}