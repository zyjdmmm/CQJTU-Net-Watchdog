package com.cqjtu.campusnet;

import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.List;
import java.util.Random;
import java.util.regex.Pattern;

/**
 * Pure Java URL builders (no Android dependencies) so the exact request format
 * can be host-tested and compared with the desktop CampusNetHttp watchdog.
 *
 * AC parameters are NEVER hardcoded: the caller passes manual overrides,
 * dynamically extracted portal values, or empty strings (wired direct).
 */
public final class PortalUrls {
    public static final String PORTAL_HOST = "172.19.7.17";
    public static final String PORTAL_URL = "http://172.19.7.17/";
    public static final String CHKSTATUS_BASE = "http://172.19.7.17/drcom/chkstatus?callback=dr1001&v=";
    public static final String PROBE_204_URL = "http://connect.rom.miui.com/generate_204";
    public static final String LOGIN_ENDPOINT = "http://172.19.7.17:801/eportal/portal/login";
    public static final String LOGOUT_ENDPOINT = "http://172.19.7.17:801/eportal/portal/logout";

    // Legacy Wi-Fi AC: last fallback only; Android phones are Wi-Fi clients.
    public static final String LEGACY_WIFI_AC_IP = "172.30.20.254";
    public static final String LEGACY_WIFI_AC_NAME = "Ruijie_Ac_e7b008";

    public static final String BROWSER_UA =
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            + "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0";
    public static final String LOGIN_UA = BROWSER_UA + "|sw:1536|sh:864|dpr:1.0000000149011612";

    private static final Random RANDOM = new Random();
    private static final Pattern REDACT = Pattern.compile("(?i)(user_password|password|upass)=([^&]*)");

    private PortalUrls() {}

    private static String enc(String value) {
        try {
            return URLEncoder.encode(value == null ? "" : value, "UTF-8");
        } catch (Exception e) {
            return "";
        }
    }

    private static String trim(String value) {
        return value == null ? "" : value.trim();
    }

    private static String buildQuery(String[][] params) {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < params.length; i++) {
            if (i > 0) sb.append('&');
            sb.append(enc(params[i][0])).append('=').append(enc(params[i][1]));
        }
        return sb.toString();
    }

    public static String manualPageUrl(String ip, String acIp, String acName) {
        return "http://" + PORTAL_HOST + "/a79.htm?wlanuserip=" + enc(trim(ip))
                + "&wlanacip=" + enc(trim(acIp)) + "&wlanacname=" + enc(trim(acName));
    }

    public static String chkstatusUrl() {
        return CHKSTATUS_BASE + (1000 + RANDOM.nextInt(9000)) + "&lang=zh";
    }

    public static String buildLogoutUrl(String ip) {
        String[][] params = new String[][] {
                {"callback", "dr" + (1001 + RANDOM.nextInt(999))},
                {"login_method", "1"},
                {"user_account", "drcom"},
                {"user_password", "123"},
                {"ac_logout", "1"},
                {"register_mode", "1"},
                {"wlan_user_ip", ip == null ? "" : ip},
                {"wlan_user_ipv6", ""},
                {"wlan_vlan_id", "1"},
                {"wlan_user_mac", "000000000000"},
                {"wlan_ac_ip", ""},
                {"wlan_ac_name", ""},
                {"jsVersion", "4.2.2"},
                {"v", String.valueOf(500 + RANDOM.nextInt(9500))},
                {"lang", "zh"},
        };
        return LOGOUT_ENDPOINT + "?" + buildQuery(params);
    }

    public static String buildLoginUrl(String account, String password, String isp, String acIp, String acName, String ip) {
        String acc = account == null ? "" : account.trim();
        String pwd = password == null ? "" : password;
        String suffix = ispSuffix(isp);
        String safeAcIp = trim(acIp);
        String safeAcName = trim(acName);
        String[][] params = new String[][] {
                {"callback", "dr1006"},
                {"login_method", "1"},
                {"user_account", ",0," + acc + suffix},
                {"user_password", pwd},
                {"wlan_user_ip", ip == null ? "" : ip},
                {"wlan_user_ipv6", ""},
                {"wlan_user_mac", "000000000000"},
                {"wlan_vlan_id", "0"},
                {"wlan_ac_ip", safeAcIp},
                {"wlan_ac_name", safeAcName},
                {"mac_type", "0"},
                {"UA", LOGIN_UA},
                {"jsVersion", "4.2.2"},
                {"terminal_type", "1"},
                {"lang", "zh-cn"},
                {"v", String.valueOf(500 + RANDOM.nextInt(9500))},
                {"lang", "zh"},
        };
        return LOGIN_ENDPOINT + "?" + buildQuery(params);
    }

    /**
     * Ordered AC candidates: manual override -> dynamic portal context ->
     * empty ("", "") for direct access -> legacy Wi-Fi AC (only when wireless).
     * Each entry is {acIp, acName, source}.
     */
    public static List<String[]> buildAcCandidates(String manualIp, String manualName,
                                                   String dynamicIp, String dynamicName,
                                                   boolean wireless) {
        List<String[]> out = new ArrayList<>();
        List<String> seen = new ArrayList<>();
        addCandidate(out, seen, trim(manualIp), trim(manualName), "manual");
        addCandidate(out, seen, trim(dynamicIp), trim(dynamicName), "portal");
        addCandidate(out, seen, "", "", "empty");
        if (wireless) {
            addCandidate(out, seen, LEGACY_WIFI_AC_IP, LEGACY_WIFI_AC_NAME, "legacy_wifi");
        }
        return out;
    }

    private static void addCandidate(List<String[]> out, List<String> seen,
                                     String ip, String name, String source) {
        if (ip.isEmpty() && name.isEmpty() && !"empty".equals(source)) return;
        String key = ip + "\n" + name;
        if (seen.contains(key)) return;
        seen.add(key);
        out.add(new String[] {ip, name, source});
    }

    public static String normalizeIsp(String isp) {
        if (isp == null) return "telecom";
        String v = isp.trim().toLowerCase();
        while (v.startsWith("@")) v = v.substring(1);
        if (v.equals("telecom") || v.equals("ct") || v.equals("电信")) return "telecom";
        if (v.equals("cmcc") || v.equals("移动")) return "cmcc";
        if (v.equals("unicom") || v.equals("cu") || v.equals("联通")) return "unicom";
        if (v.equals("campus") || v.equals("none") || v.equals("default")
                || v.equals("校园网") || v.equals("无后缀")) return "campus";
        return "telecom";
    }

    public static String ispSuffix(String isp) {
        String code = normalizeIsp(isp);
        if (code.equals("cmcc")) return "@cmcc";
        if (code.equals("unicom")) return "@unicom";
        if (code.equals("campus")) return "";
        return "@telecom";
    }

    public static String redactUrl(String url) {
        if (url == null) return "";
        return REDACT.matcher(url).replaceAll("$1=***");
    }
}