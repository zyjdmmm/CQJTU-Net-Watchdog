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
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Portal HTTP flow on the active Wi-Fi network:
 *   probe no-redirect 204/portal page for dynamic AC -> chkstatus ->
 *   conditional logout only for fake-online / session conflict -> login with
 *   candidate AC list -> verify baidu is really reachable.
 * No hardcoded AC; manual AC override is optional and tried first.
 */
public final class PortalClient {
    private static final String TAG = "CampusNetWatchdog";
    private static final Pattern RESULT_RE = Pattern.compile("\"result\"\\s*:\\s*(-?\\d+)");
    private static final Pattern UID_RE = Pattern.compile("\"uid\"\\s*:\\s*\"([^\"]*)\"");
    private static final Pattern IP_RE = Pattern.compile("\"v4?6?ip\"\\s*:\\s*\"([^\"]*)\"");
    private static final Pattern V4IP_RE = Pattern.compile("\"v4ip\"\\s*:\\s*\"([^\"]*)\"");
    private static final Pattern V46IP_RE = Pattern.compile("\"v46ip\"\\s*:\\s*\"([^\"]*)\"");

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
        public final String location;
        public HttpResult(int status, String body) {
            this(status, body, "");
        }
        public HttpResult(int status, String body, String location) {
            this.status = status;
            this.body = body == null ? "" : body;
            this.location = location == null ? "" : location;
        }
    }

    public static class ProbeResult {
        public final PortalContext context;
        public final int probeStatus;
        public final int portalStatus;
        ProbeResult(PortalContext context, int probeStatus, int portalStatus) {
            this.context = context;
            this.probeStatus = probeStatus;
            this.portalStatus = portalStatus;
        }
    }

    public static class ChkStatus {
        public boolean parsed = false;
        public boolean online = false;
        public int result = -1;
        public String ip = "";
        public String account = "";
    }

    public static String manualPageUrl(AppConfig.Settings s, String ip, String acIp, String acName) {
        return PortalUrls.manualPageUrl(ip, acIp, acName);
    }

    public static String buildLogoutUrl(String ip) {
        return PortalUrls.buildLogoutUrl(ip);
    }

    public static String buildLoginUrl(AppConfig.Settings s, String ip, String acIp, String acName) {
        return PortalUrls.buildLoginUrl(s.account, s.password, s.isp, acIp, acName, ip);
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

    public static int resultCode(String body) {
        if (body == null) return -1;
        Matcher m = RESULT_RE.matcher(body);
        if (!m.find()) return -1;
        try {
            return Integer.parseInt(m.group(1));
        } catch (Exception e) {
            return -1;
        }
    }

    private static String firstGroup(Pattern pattern, String body) {
        if (body == null) return "";
        Matcher m = pattern.matcher(body);
        if (m.find() && m.group(1) != null) return m.group(1).trim();
        return "";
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
        return httpGet(url, wifi, referer, connectMs, readMs, true);
    }

    public static HttpResult httpGet(String url, Network wifi, String referer,
                                     int connectMs, int readMs, boolean followRedirects) {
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
            conn.setInstanceFollowRedirects(followRedirects);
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
            String location = conn.getHeaderField("Location");
            InputStream is;
            if (code >= 300) {
                is = conn.getErrorStream();
            } else {
                is = conn.getInputStream();
            }
            String body = readLimited(is, 32768);
            if (is != null) {
                try { is.close(); } catch (Throwable ignored) {}
            }
            return new HttpResult(code, body, location);
        } catch (Throwable t) {
            return new HttpResult(0, "ERR:" + t.getClass().getSimpleName() + ":" + t.getMessage(), "");
        } finally {
            if (conn != null) {
                try { conn.disconnect(); } catch (Throwable ignored) {}
            }
        }
    }

    private static final String[] PORTAL_MARKERS = new String[] {
            "172.19.7.17", "a79.htm", "wlanacip", "wlanacname", "wlanuserip",
            "drcom", "eportal", "portal/login"
    };

    public static class LightProbe {
        public boolean online;
        public boolean portal;
    }

    /** Cheap online probe via generate_204 (no redirects, no proxy). */
    public static LightProbe probeOnlineLight(Network wifi) {
        LightProbe p = new LightProbe();
        HttpResult r = httpGet(PortalUrls.PROBE_204_URL, wifi, null, 1800, 2200, false);
        p.online = r.status == 204;
        if (!p.online) {
            String text = ((r.location == null ? "" : r.location) + "\n"
                    + (r.body == null ? "" : r.body)).toLowerCase(Locale.US);
            for (String marker : PORTAL_MARKERS) {
                if (text.contains(marker)) {
                    p.portal = true;
                    break;
                }
            }
        }
        return p;
    }

    /** Baidu fallback, only consulted when the 204 probe is ambiguous. */
    public static boolean isBaiduReachable(Network wifi) {
        HttpResult r = httpGet(AppConfig.BAIDU_URL, wifi, null, 4000, 5000);
        if (r.status != 200) return false;
        return r.body.toLowerCase(Locale.US).contains("baidu");
    }

    /**
     * Periodic online check with transient-failure debounce:
     * 204 probe -> retry once after 600ms -> portal intercept x2 means offline
     * -> otherwise one Baidu fallback. Normal online operation never hits Baidu.
     */
    public static boolean isOnline(Network wifi) {
        LightProbe first = probeOnlineLight(wifi);
        if (first.online) return true;
        try {
            Thread.sleep(600L);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return false;
        }
        LightProbe second = probeOnlineLight(wifi);
        if (second.online) return true;
        if (first.portal && second.portal) return false;
        return isBaiduReachable(wifi);
    }

    /** Post-login verification: poll generate_204; Baidu only as a rare fallback. */
    public static boolean verifyOnlineAfterLogin(Network wifi, long timeoutMs) {
        long deadline = System.currentTimeMillis() + Math.max(600L, timeoutMs);
        boolean hadNonPortalFailure = false;
        while (true) {
            if (Thread.currentThread().isInterrupted()) return false;
            LightProbe p = probeOnlineLight(wifi);
            if (p.online) return true;
            if (!p.portal) hadNonPortalFailure = true;
            long remaining = deadline - System.currentTimeMillis();
            if (remaining <= 50L) break;
            try {
                Thread.sleep(Math.min(550L, remaining));
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                return false;
            }
        }
        if (hadNonPortalFailure && timeoutMs >= 3000L) {
            return isBaiduReachable(wifi);
        }
        return false;
    }

    public static ProbeResult probePortalContext(Network wifi) {
        PortalContext ctx = new PortalContext();
        HttpResult p204 = httpGet(PortalUrls.PROBE_204_URL, wifi, null, 3000, 3000, false);
        PortalContext c1 = PortalContext.extract(p204.location, p204.body);
        mergeIfEmpty(ctx, c1, "probe");
        HttpResult portal = httpGet(PortalUrls.PORTAL_URL, wifi, null, 3000, 3000, false);
        PortalContext c2 = PortalContext.extract(portal.location, portal.body);
        mergeIfEmpty(ctx, c2, "portal");
        Log.i(TAG, "portal probe: http204=" + p204.status + " portal=" + portal.status
                + " ac_ip=" + (ctx.acIp.isEmpty() ? "(none)" : ctx.acIp)
                + " ac_name=" + (ctx.acName.isEmpty() ? "(none)" : ctx.acName)
                + " user_ip=" + (ctx.userIp.isEmpty() ? "(none)" : ctx.userIp)
                + " source=" + (ctx.source.isEmpty() ? "-" : ctx.source));
        return new ProbeResult(ctx, p204.status, portal.status);
    }

    private static void mergeIfEmpty(PortalContext dst, PortalContext src, String prefix) {
        boolean took = false;
        if (dst.acIp.isEmpty() && !src.acIp.isEmpty()) { dst.acIp = src.acIp; took = true; }
        if (dst.acName.isEmpty() && !src.acName.isEmpty()) { dst.acName = src.acName; took = true; }
        if (dst.userIp.isEmpty() && !src.userIp.isEmpty()) { dst.userIp = src.userIp; took = true; }
        if (took && dst.source.isEmpty()) dst.source = prefix + "_" + (src.source.isEmpty() ? "body" : src.source);
    }

    public static ChkStatus queryChkstatus(Network wifi) {
        ChkStatus s = new ChkStatus();
        HttpResult r = httpGet(PortalUrls.chkstatusUrl(), wifi, null, 4000, 4000, false);
        if (r.status != 200 || r.body.isEmpty()) return s;
        String body = r.body;
        Matcher rm = RESULT_RE.matcher(body);
        if (!rm.find()) return s;
        try {
            s.result = Integer.parseInt(rm.group(1));
        } catch (Exception e) {
            return s;
        }
        s.parsed = true;
        s.account = firstGroup(UID_RE, body);
        String ip = firstGroup(V4IP_RE, body);
        if (ip.isEmpty()) ip = firstGroup(V46IP_RE, body);
        if (ip.isEmpty()) ip = firstGroup(IP_RE, body);
        if (ip.isEmpty() || ip.equals("0.0.0.0")) ip = "";
        s.ip = ip;
        s.online = (s.result == 1) && (!s.account.isEmpty() || !s.ip.isEmpty());
        return s;
    }

    public static boolean isConflict(HttpResult r) {
        if (r == null) return false;
        String text = (r.body == null ? "" : r.body).toLowerCase(Locale.US);
        return text.contains("已在线") || text.contains("已经在线") || text.contains("在线中")
                || text.contains("会话冲突") || text.contains("重复登录")
                || text.contains("already online") || text.contains("session conflict")
                || text.contains("multiple login") || text.contains("account online")
                || text.contains("max online");
    }

    public static boolean logout(String ip, Network wifi) {
        HttpResult r = httpGet(buildLogoutUrl(ip), wifi, AppConfig.PORTAL_URL, 6000, 7000);
        Log.i(TAG, "HTTP logout result: http=" + r.status + " " + summary(r.body));
        return r.status == 200;
    }

    public static HttpResult login(AppConfig.Settings s, String ip, Network wifi) {
        return login(s, ip, wifi, s.acIp, s.acName);
    }

    public static HttpResult login(AppConfig.Settings s, String ip, Network wifi, String acIp, String acName) {
        String url = buildLoginUrl(s, ip, acIp, acName);
        Log.i(TAG, "HTTP login request: " + redactUrl(url));
        HttpResult r = httpGet(url, wifi, manualPageUrl(s, ip, acIp, acName), 7000, 9000);
        Log.i(TAG, "HTTP login result: http=" + r.status + " " + summary(r.body));
        return r;
    }
}