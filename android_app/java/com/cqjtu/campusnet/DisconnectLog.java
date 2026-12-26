package com.cqjtu.campusnet;

import android.content.Context;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/**
 * Operator-initiated disconnect event log stored in app-private files.
 * Only recorded when enabled, on an online -> offline transition while Wi-Fi
 * is still connected, and never after an explicit user stop/logout or Wi-Fi
 * disconnect.  No credentials or network identifiers are written here.
 */
public final class DisconnectLog {
    private static final String FILE_NAME = "disconnect_events.log";
    private static final String HEADER =
            "# 运营商主动断线日志（仅记录看门狗运行期间、网络链路正常但被运营商断开的时刻）\n";
    private static final Object LOCK = new Object();

    private DisconnectLog() {}

    public static File file(Context ctx) {
        return new File(ctx.getApplicationContext().getFilesDir(), FILE_NAME);
    }

    public static boolean isEnabled(Context ctx) {
        return AppConfig.load(ctx).logDisconnects;
    }

    private static void ensureHeader(Context ctx) {
        File f = file(ctx);
        if (f.exists() && f.length() > 0L) return;
        try {
            FileOutputStream out = new FileOutputStream(f, false);
            try {
                out.write(HEADER.getBytes("UTF-8"));
            } finally {
                out.close();
            }
        } catch (Throwable ignored) {}
    }

    private static void appendLine(Context ctx, String line) {
        try {
            ensureHeader(ctx);
            FileOutputStream out = new FileOutputStream(file(ctx), true);
            try {
                out.write((line + "\n").getBytes("UTF-8"));
            } finally {
                out.close();
            }
        } catch (Throwable ignored) {}
    }

    public static boolean appendOperatorDisconnect(Context ctx, String ip) {
        if (!isEnabled(ctx)) return false;
        String ts = new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.getDefault()).format(new Date());
        String safeIp = (ip == null || ip.trim().isEmpty()) ? "未知" : ip.trim();
        String line = ts + "  运营商主动断开连接（Wi-Fi 仍连接，IP " + safeIp
                + "；看门狗检测到外网不可达）";
        synchronized (LOCK) {
            appendLine(ctx, line);
        }
        return true;
    }

    /** Returns the last maxLines log entries, newest last, or "" when empty. */
    public static String readTail(Context ctx, int maxLines) {
        synchronized (LOCK) {
            File f = file(ctx);
            if (!f.exists()) return "";
            List<String> lines = new ArrayList<>();
            BufferedReader reader = null;
            try {
                reader = new BufferedReader(new InputStreamReader(new FileInputStream(f), "UTF-8"));
                String line;
                while ((line = reader.readLine()) != null) {
                    String t = line.trim();
                    if (t.isEmpty() || t.startsWith("#")) continue;
                    lines.add(line);
                }
            } catch (Throwable ignored) {
                return "";
            } finally {
                try { if (reader != null) reader.close(); } catch (Throwable ignored) {}
            }
            if (lines.isEmpty()) return "";
            int start = Math.max(0, lines.size() - Math.max(1, maxLines));
            StringBuilder sb = new StringBuilder();
            for (int i = start; i < lines.size(); i++) {
                if (sb.length() > 0) sb.append("\n");
                sb.append(lines.get(i));
            }
            return sb.toString();
        }
    }
}