package com.cqjtu.campusnet;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.util.List;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;
import android.util.Log;

/** Network helpers that always operate on the currently connected Wi-Fi network. */
public final class NetworkHelper {
    private static final String TAG = "CampusNetWatchdog";

    private NetworkHelper() {}

    public static Network getWifiNetwork(ConnectivityManager cm) {
        if (cm == null) return null;
        try {
            Network[] networks = cm.getAllNetworks();
            if (networks != null) {
                Network fallback = null;
                for (Network n : networks) {
                    NetworkCapabilities caps = cm.getNetworkCapabilities(n);
                    if (caps == null) continue;
                    if (!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) continue;
                    if (caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) {
                        return n;
                    }
                    if (fallback == null) fallback = n;
                }
                if (fallback != null) return fallback;
            }
            Network active = cm.getActiveNetwork();
            NetworkCapabilities caps = cm.getNetworkCapabilities(active);
            if (caps != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                return active;
            }
        } catch (Throwable t) {
            Log.w(TAG, "getWifiNetwork failed: " + t);
        }
        return null;
    }

    public static String getWifiIp(ConnectivityManager cm, Network wifi, Context ctx) {
        if (wifi != null && cm != null) {
            try {
                LinkProperties lp = cm.getLinkProperties(wifi);
                if (lp != null) {
                    List<LinkAddress> addresses = lp.getLinkAddresses();
                    if (addresses != null) {
                        for (LinkAddress la : addresses) {
                            InetAddress addr = la.getAddress();
                            if (addr instanceof Inet4Address && !addr.isLoopbackAddress() && !addr.isLinkLocalAddress()) {
                                String host = addr.getHostAddress();
                                if (host != null && !host.isEmpty()) return host;
                            }
                        }
                    }
                }
            } catch (Throwable t) {
                Log.w(TAG, "LinkProperties IP failed: " + t);
            }
        }
        // Fallback for devices where LinkProperties is empty while DHCP is settling.
        try {
            WifiManager wm = (WifiManager) ctx.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wm != null) {
                WifiInfo info = wm.getConnectionInfo();
                if (info != null) {
                    int ip = info.getIpAddress();
                    if (ip != 0) {
                        return String.format(java.util.Locale.US, "%d.%d.%d.%d",
                                (ip & 0xff), ((ip >> 8) & 0xff), ((ip >> 16) & 0xff), ((ip >> 24) & 0xff));
                    }
                }
            }
        } catch (Throwable t) {
            Log.w(TAG, "WifiManager IP fallback failed: " + t);
        }
        return "";
    }
}