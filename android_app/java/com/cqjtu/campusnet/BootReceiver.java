package com.cqjtu.campusnet;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.util.Log;

/** Restarts the watchdog after reboot, app update, or unlock when the user left it running. */
public class BootReceiver extends BroadcastReceiver {
    private static final String TAG = "CampusNetWatchdog";

    @Override
    public void onReceive(Context context, Intent intent) {
        String action = intent != null ? intent.getAction() : null;
        if (action == null) return;
        if (!Intent.ACTION_BOOT_COMPLETED.equals(action)
                && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)
                && !Intent.ACTION_USER_PRESENT.equals(action)) {
            return;
        }
        if (!AppConfig.isConfigured(context) || !AppConfig.wantRunning(context)) {
            Log.i(TAG, "boot receiver: watchdog not wanted; skip");
            return;
        }
        try {
            Intent svc = new Intent(context, WatchdogService.class).setAction(WatchdogService.ACTION_START);
            if (Build.VERSION.SDK_INT >= 26) {
                context.startForegroundService(svc);
            } else {
                context.startService(svc);
            }
            Log.i(TAG, "boot receiver: foreground service start requested");
        } catch (Throwable t) {
            Log.e(TAG, "boot receiver start failed: " + t);
        }
    }
}