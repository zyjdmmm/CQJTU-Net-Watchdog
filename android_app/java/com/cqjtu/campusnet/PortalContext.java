package com.cqjtu.campusnet;

import java.net.URLDecoder;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pure-Java extraction of dynamic portal context (wlanacip / wlanacname /
 * wlanuserip) from a no-redirect Location header or page body. No Android
 * dependencies, so it can be unit-tested on a desktop JVM.
 */
public final class PortalContext {
    public String acIp = "";
    public String acName = "";
    public String userIp = "";
    public String source = "";

    private static final Pattern PAIR = Pattern.compile(
            "(?i)[\"']?\\b(wlanacip|wlanacname|wlanuserip)\\b[\"']?\\s*[:=]\\s*[\"']?([^&\"'\\s<>?#\\\\,;]+)");
    private static final Pattern INPUT_TAG = Pattern.compile(
            "(?is)<input\\b[^>]*\\bname\\s*=\\s*[\"']?(wlanacip|wlanacname|wlanuserip)[\"']?[^>]*\\bvalue\\s*=\\s*[\"']?([^\"'\\s>]+)");
    private static final Pattern AC_NAME_STOP = Pattern.compile("[<>\"'\\\\\\s]");

    public PortalContext() {}

    private static String decode(String text) {
        try {
            return URLDecoder.decode(text, "UTF-8");
        } catch (Exception e) {
            return text;
        }
    }

    private static boolean validIpv4(String ip) {
        if (ip == null || ip.isEmpty() || "0.0.0.0".equals(ip)) return false;
        String[] parts = ip.split("\\.");
        if (parts.length != 4) return false;
        try {
            for (String p : parts) {
                int v = Integer.parseInt(p);
                if (v < 0 || v > 255) return false;
            }
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    private static void assign(PortalContext out, String key, String value, boolean overwrite) {
        String field = key == null ? "" : key.toLowerCase();
        String v = value == null ? "" : decode(value).trim();
        if (v.isEmpty()) return;
        if ("wlanacip".equals(field) && (overwrite || out.acIp.isEmpty())) out.acIp = v;
        if ("wlanacname".equals(field) && (overwrite || out.acName.isEmpty())) out.acName = v;
        if ("wlanuserip".equals(field) && (overwrite || out.userIp.isEmpty())) out.userIp = v;
    }

    private static void scan(String raw, PortalContext out, boolean overwrite) {
        if (raw == null || raw.isEmpty()) return;
        String text = decode(raw)
                .replace("&amp;", "&")
                .replace("\\/", "/")
                .replace("\\u0026", "&");
        Matcher m = PAIR.matcher(text);
        while (m.find()) assign(out, m.group(1), m.group(2), overwrite);
        Matcher t = INPUT_TAG.matcher(text);
        while (t.find()) assign(out, t.group(1), t.group(2), overwrite);
    }

    public static PortalContext extract(String location, String body) {
        PortalContext out = new PortalContext();
        boolean hasLoc = location != null && !location.isEmpty();
        if (hasLoc) {
            scan(location, out, true);
            if (!out.acIp.isEmpty() || !out.acName.isEmpty() || !out.userIp.isEmpty()) out.source = "location";
        }
        if (body != null && !body.isEmpty()) {
            PortalContext bodyCtx = new PortalContext();
            scan(body, bodyCtx, true);
            if (out.acIp.isEmpty()) out.acIp = bodyCtx.acIp;
            if (out.acName.isEmpty()) out.acName = bodyCtx.acName;
            if (out.userIp.isEmpty()) out.userIp = bodyCtx.userIp;
            if (out.source.isEmpty() && (!out.acIp.isEmpty() || !out.acName.isEmpty() || !out.userIp.isEmpty())) {
                out.source = "body";
            }
        }
        if (!validIpv4(out.acIp)) out.acIp = "";
        if (!validIpv4(out.userIp)) out.userIp = "";
        if (!out.acName.isEmpty()) {
            Matcher stop = AC_NAME_STOP.matcher(out.acName);
            if (stop.find()) out.acName = out.acName.substring(0, stop.start());
            if (out.acName.length() > 128) out.acName = out.acName.substring(0, 128);
        }
        return out;
    }

    public boolean hasAny() {
        return !acIp.isEmpty() || !acName.isEmpty() || !userIp.isEmpty();
    }
}