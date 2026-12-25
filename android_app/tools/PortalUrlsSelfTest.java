import com.cqjtu.campusnet.PortalContext;
import com.cqjtu.campusnet.PortalUrls;

import java.net.URLDecoder;
import java.util.ArrayList;
import java.util.List;

/** Host-side check that generated portal URLs and dynamic AC context are correct. */
public class PortalUrlsSelfTest {
    private static void check(boolean cond, String message) {
        if (!cond) throw new RuntimeException("CHECK FAILED: " + message);
    }

    private static List<String[]> parsePairs(String url) throws Exception {
        List<String[]> pairs = new ArrayList<>();
        String query = url.substring(url.indexOf('?') + 1);
        for (String part : query.split("&")) {
            int eq = part.indexOf('=');
            if (eq < 0) continue;
            String k = URLDecoder.decode(part.substring(0, eq), "UTF-8");
            String v = URLDecoder.decode(part.substring(eq + 1), "UTF-8");
            pairs.add(new String[] {k, v});
        }
        return pairs;
    }

    private static boolean has(List<String[]> pairs, String k, String v) {
        for (String[] p : pairs) if (p[0].equals(k) && p[1].equals(v)) return true;
        return false;
    }

    public static void main(String[] args) throws Exception {
        String ip = "10.0.0.55";
        String dynIp = "172.30.21.9";
        String dynName = "AC_New";
        String login = PortalUrls.buildLoginUrl("friend01", "pw for friend?", "@telecom",
                dynIp, dynName, ip);
        check(login.startsWith(PortalUrls.LOGIN_ENDPOINT + "?"), "login endpoint");
        List<String[]> pairs = parsePairs(login);
        check(has(pairs, "login_method", "1"), "login_method");
        check(has(pairs, "user_account", ",0,friend01@telecom"), "user_account with isp");
        check(has(pairs, "user_password", "pw for friend?"), "password encoding");
        check(has(pairs, "wlan_user_ip", ip), "dynamic wifi ip");
        check(has(pairs, "wlan_user_mac", "000000000000"), "zero mac placeholder");
        check(has(pairs, "wlan_ac_ip", dynIp), "dynamic AC IP honored");
        check(has(pairs, "wlan_ac_name", dynName), "dynamic AC name honored");
        check(has(pairs, "terminal_type", "1"), "terminal_type");
        check(has(pairs, "mac_type", "0"), "mac_type");
        check(has(pairs, "lang", "zh-cn") && has(pairs, "lang", "zh"), "duplicate lang params");
        int langCount = 0;
        for (String[] p : pairs) if (p[0].equals("lang")) langCount++;
        check(langCount == 2, "two lang params");

        // No hardcoded AC fallback when caller passes empty AC (wired direct / dynamic probe).
        String blankAc = PortalUrls.buildLoginUrl("friend01", "pw", "telecom", "", "", ip);
        check(!blankAc.contains("172.30.20.254") && !blankAc.contains("Ruijie_Ac_e7b008"), "no hardcoded AC fallback");
        List<String[]> blankPairs = parsePairs(blankAc);
        check(has(blankPairs, "wlan_ac_ip", "") && has(blankPairs, "wlan_ac_name", ""), "blank AC stays blank");

        String redacted = PortalUrls.redactUrl(login);
        check(!redacted.contains("pw for friend?"), "password redacted");
        check(redacted.contains("user_password=***"), "redacted marker");

        String logout = PortalUrls.buildLogoutUrl(ip);
        check(logout.startsWith(PortalUrls.LOGOUT_ENDPOINT + "?"), "logout endpoint");
        check(logout.contains("ac_logout=1") && logout.contains("wlan_user_ip=" + ip), "logout params");

        String manual = PortalUrls.manualPageUrl(ip, dynIp, dynName);
        check(manual.equals("http://172.19.7.17/a79.htm?wlanuserip=10.0.0.55&wlanacip=172.30.21.9&wlanacname=AC_New"), "dynamic manual url");
        String manualBlank = PortalUrls.manualPageUrl(ip, "", "");
        check(manualBlank.endsWith("wlanacip=&wlanacname="), "manual url does not inject hardcoded AC");

        String cmcc = PortalUrls.buildLoginUrl("friend01", "pw", "cmcc", dynIp, dynName, ip);
        check(cmcc.contains("user_account=%2C0%2Cfriend01%40cmcc"), "cmcc suffix");
        String unicom = PortalUrls.buildLoginUrl("friend01", "pw", "unicom", dynIp, dynName, ip);
        check(unicom.contains("user_account=%2C0%2Cfriend01%40unicom"), "unicom suffix");
        String campus = PortalUrls.buildLoginUrl("friend01", "pw", "campus", dynIp, dynName, ip);
        check(campus.contains("user_account=%2C0%2Cfriend01&"), "campus no suffix");
        check(PortalUrls.normalizeIsp("@cmcc").equals("cmcc"), "normalize cmcc");
        check(PortalUrls.normalizeIsp("campus").equals("campus"), "normalize campus");

        // AC candidate ordering: manual -> dynamic -> empty -> legacy (wireless only).
        List<String[]> cands = PortalUrls.buildAcCandidates("1.2.3.4", "Manual_AC", dynIp, dynName, true);
        check(cands.size() == 4, "wireless has four candidates");
        check(cands.get(0)[2].equals("manual") && cands.get(1)[2].equals("portal")
                && cands.get(2)[2].equals("empty") && cands.get(3)[2].equals("legacy_wifi"), "wireless order");
        check(cands.get(3)[0].equals(PortalUrls.LEGACY_WIFI_AC_IP), "legacy last for wireless");
        List<String[]> wired = PortalUrls.buildAcCandidates("", "", dynIp, dynName, false);
        check(wired.size() == 2 && wired.get(0)[2].equals("portal") && wired.get(1)[2].equals("empty"), "non-wireless excludes legacy");
        List<String[]> dedup = PortalUrls.buildAcCandidates("", "", PortalUrls.LEGACY_WIFI_AC_IP, PortalUrls.LEGACY_WIFI_AC_NAME, true);
        check(dedup.size() == 2 && dedup.get(0)[2].equals("portal") && dedup.get(1)[2].equals("empty"), "legacy deduped against dynamic");

        // Dynamic portal context extraction from Location and body.
        PortalContext loc = PortalContext.extract(
                "http://172.19.7.17/a79.htm?wlanuserip=10.0.0.14&wlanacip=172.30.21.9&wlanacname=AC_New", "");
        check(loc.acIp.equals("172.30.21.9") && loc.acName.equals("AC_New") && loc.userIp.equals("10.0.0.14"), "location context");
        PortalContext bodyCtx = PortalContext.extract("", "<input name=\"wlanacip\" value=\"172.30.88.8\">"
                + "<script>var u='a79.htm?wlanuserip=10.1.2.3%26wlanacname=AC_JS';</script>");
        check(bodyCtx.acIp.equals("172.30.88.8") && bodyCtx.userIp.equals("10.1.2.3") && bodyCtx.acName.equals("AC_JS"), "body context");
        System.out.println("PORTAL_URL_SELFTEST_OK");
    }
}