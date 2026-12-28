package com.cqjtu.campusnet;

import android.Manifest;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.wifi.WifiConfiguration;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;
import android.net.wifi.WifiNetworkSuggestion;
import android.os.Build;
import android.provider.Settings;
import android.util.Log;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Helpers for automatically switching to the campus Wi-Fi (cqjtu-wlan).
 *
 * Android 10+ forbids apps from directly enabling a saved network. The supported
 * route is a Wi-Fi network suggestion (persisted by the system) plus, when the
 * phone is currently on another network, the system "add/connect network" sheet.
 * The watchdog then waits for the system to connect and performs portal login.
 */
public final class SchoolWifiConnector {
    private static final String TAG = "CampusNetWatchdog";

    private SchoolWifiConnector() {}

    public static String[] requiredRuntimePermissions() {
        if (Build.VERSION.SDK_INT >= 33) {
            return new String[] { Manifest.permission.NEARBY_WIFI_DEVICES };
        }
        return new String[0];
    }

    public static boolean hasWifiPermission(Context ctx) {
        try {
            if (Build.VERSION.SDK_INT < 33) return true;
            return ctx.checkSelfPermission(Manifest.permission.NEARBY_WIFI_DEVICES)
                    == PackageManager.PERMISSION_GRANTED;
        } catch (Throwable t) {
            return false;
        }
    }

    public static boolean isWifiEnabled(Context ctx) {
        try {
            WifiManager wm = (WifiManager) ctx.getApplicationContext()
                    .getSystemService(Context.WIFI_SERVICE);
            return wm != null && wm.isWifiEnabled();
        } catch (Throwable t) {
            Log.w(TAG, "isWifiEnabled failed: " + t);
            return false;
        }
    }

    private static String normalizeSsid(String raw) {
        if (raw == null) return "";
        String s = raw.trim();
        if (s.length() >= 2 && s.startsWith("\"") && s.endsWith("\"")) {
            s = s.substring(1, s.length() - 1);
        }
        if (s.isEmpty() || s.equalsIgnoreCase("<unknown ssid>") || s.equals("0x")) {
            return "";
        }
        return s;
    }

    /** Best-effort current SSID; returns "" when the OS redacts it. */
    @SuppressWarnings("deprecation")
    public static String currentSsid(Context ctx, Network wifi) {
        String ssid = "";
        try {
            WifiManager wm = (WifiManager) ctx.getApplicationContext()
                    .getSystemService(Context.WIFI_SERVICE);
            if (wm != null) {
                WifiInfo info = wm.getConnectionInfo();
                if (info != null) ssid = normalizeSsid(info.getSSID());
            }
        } catch (Throwable t) {
            Log.w(TAG, "WifiInfo SSID read failed: " + t);
        }
        if (!ssid.isEmpty()) return ssid;
        try {
            ConnectivityManager cm = (ConnectivityManager) ctx.getApplicationContext()
                    .getSystemService(Context.CONNECTIVITY_SERVICE);
            Network n = wifi != null ? wifi : NetworkHelper.getWifiNetwork(cm);
            if (cm != null && n != null && Build.VERSION.SDK_INT >= 29) {
                NetworkCapabilities caps = cm.getNetworkCapabilities(n);
                if (caps != null && caps.getTransportInfo() instanceof WifiInfo) {
                    WifiInfo ti = (WifiInfo) caps.getTransportInfo();
                    ssid = normalizeSsid(ti.getSSID());
                }
            }
        } catch (Throwable t) {
            Log.w(TAG, "NetworkCapabilities SSID read failed: " + t);
        }
        return ssid;
    }

    /**
     * Campus Wi-Fi hands out 10.180.0.0/15 addresses. Android 13+ redacts
     * SSIDs unless the app also asks for location, which this app deliberately
     * avoids; the campus subnet is a safe fallback for detecting cqjtu-wlan.
     */
    private static boolean isCampusWifiIp(String ip) {
        if (ip == null) return false;
        String[] p = ip.trim().split("\\.");
        if (p.length != 4) return false;
        try {
            return "10".equals(p[0]) && ("180".equals(p[1]) || "181".equals(p[1]));
        } catch (Throwable t) {
            return false;
        }
    }

    public static boolean isConnectedToSchool(Context ctx, Network wifi) {
        String ssid = currentSsid(ctx, wifi);
        if (!ssid.isEmpty()) return AppConfig.WIFI_HINT.equalsIgnoreCase(ssid);
        try {
            ConnectivityManager cm = (ConnectivityManager) ctx.getApplicationContext()
                    .getSystemService(Context.CONNECTIVITY_SERVICE);
            Network n = wifi != null ? wifi : NetworkHelper.getWifiNetwork(cm);
            if (n == null) return false;
            return isCampusWifiIp(NetworkHelper.getWifiIp(cm, n, ctx));
        } catch (Throwable t) {
            return false;
        }
    }

    public static WifiNetworkSuggestion buildSuggestion() {
        return new WifiNetworkSuggestion.Builder()
                .setSsid(AppConfig.WIFI_HINT)
                .setIsAppInteractionRequired(true)
                .build();
    }

    /**
     * Add cqjtu-wlan as a system Wi-Fi suggestion. Safe to call repeatedly:
     * duplicate status means the suggestion is already registered.
     */
    public static int ensureSuggestion(Context ctx) {
        if (Build.VERSION.SDK_INT < 29) return -1;
        try {
            WifiManager wm = (WifiManager) ctx.getApplicationContext()
                    .getSystemService(Context.WIFI_SERVICE);
            if (wm == null) return -1;
            int status = wm.addNetworkSuggestions(Collections.singletonList(buildSuggestion()));
            Log.i(TAG, "addNetworkSuggestions status=" + status);
            return status;
        } catch (Throwable t) {
            Log.w(TAG, "addNetworkSuggestions failed: " + t);
            return -1;
        }
    }

    public static boolean suggestionBlocked(int status) {
        return status == WifiManager.STATUS_NETWORK_SUGGESTIONS_ERROR_APP_DISALLOWED
                || status == WifiManager.STATUS_NETWORK_SUGGESTIONS_ERROR_ADD_NOT_ALLOWED
                || status == WifiManager.STATUS_NETWORK_SUGGESTIONS_ERROR_RESTRICTED_BY_ADMIN;
    }

    /** System sheet (Android 11+) that asks the user to connect cqjtu-wlan without opening Settings. */
    public static Intent buildAddNetworksIntent(Context ctx) {
        if (Build.VERSION.SDK_INT < 30) return null;
        try {
            Intent i = new Intent(Settings.ACTION_WIFI_ADD_NETWORKS);
            ArrayList<WifiNetworkSuggestion> list = new ArrayList<>();
            list.add(buildSuggestion());
            i.putParcelableArrayListExtra(Settings.EXTRA_WIFI_NETWORK_LIST, list);
            return i;
        } catch (Throwable t) {
            Log.w(TAG, "buildAddNetworksIntent failed: " + t);
            return null;
        }
    }

    public static Intent buildWifiPanelIntent() {
        if (Build.VERSION.SDK_INT >= 29) {
            return new Intent(Settings.Panel.ACTION_WIFI);
        }
        return new Intent(Settings.ACTION_WIFI_SETTINGS);
    }

    /** Android 8/9 fallback: connect directly to the configured cqjtu-wlan network. */
    @SuppressWarnings("deprecation")
    public static boolean ensureLegacyConnection(Context ctx) {
        try {
            WifiManager wm = (WifiManager) ctx.getApplicationContext()
                    .getSystemService(Context.WIFI_SERVICE);
            if (wm == null) return false;
            if (!wm.isWifiEnabled()) return false;
            String quoted = "\"" + AppConfig.WIFI_HINT + "\"";
            WifiConfiguration target = null;
            List<WifiConfiguration> configured = wm.getConfiguredNetworks();
            if (configured != null) {
                for (WifiConfiguration cfg : configured) {
                    if (cfg != null && quoted.equals(cfg.SSID)) {
                        target = cfg;
                        break;
                    }
                }
            }
            if (target == null) {
                WifiConfiguration cfg = new WifiConfiguration();
                cfg.SSID = quoted;
                cfg.allowedKeyManagement.set(WifiConfiguration.KeyMgmt.NONE);
                int id = wm.addNetwork(cfg);
                if (id < 0) return false;
                target = new WifiConfiguration();
                target.networkId = id;
            }
            return wm.enableNetwork(target.networkId, true) && wm.reconnect();
        } catch (Throwable t) {
            Log.w(TAG, "legacy Wi-Fi connect failed: " + t);
            return false;
        }
    }
}