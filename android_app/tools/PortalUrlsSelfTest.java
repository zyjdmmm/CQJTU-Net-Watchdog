import com.cqjtu.campusnet.PortalUrls;

import java.net.URLDecoder;
import java.util.ArrayList;
import java.util.List;

/** Host-side check that the generated portal URLs match the working desktop request. */
public class PortalUrlsSelfTest {
    private static void check(boolean cond, String message) {
        if (!cond) throw new RuntimeException("CHECK FAILED: " + message);
    }

    public static void main(String[] args) throws Exception {
        String ip = "10.180.55.66";
        String login = PortalUrls.buildLoginUrl("friend01", "pw for friend?", "@telecom",
                "172.30.20.254", "Ruijie_Ac_e7b008", ip);
        check(login.startsWith(PortalUrls.LOGIN_ENDPOINT + "?"), "login endpoint");
        List<String[]> pairs = new ArrayList<>();
        for (String part : login.substring(login.indexOf('?') + 1).split("&")) {
            int eq = part.indexOf('=');
            String k = URLDecoder.decode(part.substring(0, eq), "UTF-8");
            String v = URLDecoder.decode(part.substring(eq + 1), "UTF-8");
            pairs.add(new String[] {k, v});
        }
        java.util.function.BiFunction<String, String, Boolean> has = (k, v) -> {
            for (String[] p : pairs) if (p[0].equals(k) && p[1].equals(v)) return true;
            return false;
        };
        check(has.apply("login_method", "1"), "login_method");
        check(has.apply("user_account", ",0,friend01@telecom"), "user_account with isp");
        check(has.apply("user_password", "pw for friend?"), "password encoding");
        check(has.apply("wlan_user_ip", ip), "dynamic wifi ip");
        check(has.apply("wlan_user_mac", "000000000000"), "zero mac placeholder");
        check(has.apply("wlan_ac_ip", "172.30.20.254"), "AC IP");
        check(has.apply("wlan_ac_name", "Ruijie_Ac_e7b008"), "AC name");
        check(has.apply("terminal_type", "1"), "terminal_type");
        check(has.apply("mac_type", "0"), "mac_type");
        check(has.apply("lang", "zh-cn") && has.apply("lang", "zh"), "duplicate lang params");
        int langCount = 0;
        for (String[] p : pairs) if (p[0].equals("lang")) langCount++;
        check(langCount == 2, "two lang params");

        String redacted = PortalUrls.redactUrl(login);
        check(!redacted.contains("pw for friend?"), "password redacted");
        check(redacted.contains("user_password=***"), "redacted marker");

        String logout = PortalUrls.buildLogoutUrl(ip);
        check(logout.startsWith(PortalUrls.LOGOUT_ENDPOINT + "?"), "logout endpoint");
        check(logout.contains("ac_logout=1") && logout.contains("wlan_user_ip=" + ip), "logout params");

        String manual = PortalUrls.manualPageUrl(ip, "172.30.20.254", "Ruijie_Ac_e7b008");
        check(manual.equals("http://172.19.7.17/a79.htm?wlanuserip=10.180.55.66&wlanacip=172.30.20.254&wlanacname=Ruijie_Ac_e7b008"), "manual url");

        String cmcc = PortalUrls.buildLoginUrl("friend01", "pw", "cmcc",
                "172.30.20.254", "Ruijie_Ac_e7b008", ip);
        check(cmcc.contains("user_account=%2C0%2Cfriend01%40cmcc"), "cmcc suffix");
        String unicom = PortalUrls.buildLoginUrl("friend01", "pw", "unicom",
                "172.30.20.254", "Ruijie_Ac_e7b008", ip);
        check(unicom.contains("user_account=%2C0%2Cfriend01%40unicom"), "unicom suffix");
        String campus = PortalUrls.buildLoginUrl("friend01", "pw", "campus",
                "172.30.20.254", "Ruijie_Ac_e7b008", ip);
        check(campus.contains("user_account=%2C0%2Cfriend01&"), "campus no suffix");
        check(PortalUrls.normalizeIsp("@cmcc").equals("cmcc"), "normalize cmcc");
        check(PortalUrls.normalizeIsp("campus").equals("campus"), "normalize campus");
        System.out.println("PORTAL_URL_SELFTEST_OK");
    }
}