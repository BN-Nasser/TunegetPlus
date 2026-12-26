package com.bnnasser.tuneget;

import android.app.AlarmManager;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import androidx.core.app.NotificationCompat;

/**
 * App-update notification + background check scheduling.
 * Honest limits: Android may defer the inexact alarm (Doze / battery
 * saver), so the guaranteed checks are on launch and while the app is
 * open; the alarm is a best-effort daily nudge. Tapping the
 * notification opens MainActivity with tuneget://update, which the web
 * layer turns into the in-app update screen.
 */
public final class UpdateNotifier {
    public static final String PREFS = "tuneget_update";
    public static final String CHANNEL = "tuneget_updates";
    private static final int NOTIF_ID = 4201;
    private static final int ALARM_CODE = 4202;

    private UpdateNotifier() {}

    public static SharedPreferences prefs(Context ctx) {
        return ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    public static void notifyUpdate(Context ctx, String version) {
        NotificationManager nm = (NotificationManager)
                ctx.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel ch = new NotificationChannel(
                    CHANNEL, "Tuneget updates",
                    NotificationManager.IMPORTANCE_DEFAULT);
            ch.setDescription("A new Tuneget version is ready");
            nm.createNotificationChannel(ch);
        }
        Intent open = new Intent(ctx, MainActivity.class);
        open.setAction(Intent.ACTION_VIEW);
        open.setData(android.net.Uri.parse("tuneget://update"));
        open.putExtra("openUpdate", true);
        open.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP
                | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent pi = PendingIntent.getActivity(
                ctx, NOTIF_ID, open,
                PendingIntent.FLAG_UPDATE_CURRENT
                        | PendingIntent.FLAG_IMMUTABLE);
        NotificationCompat.Builder b = new NotificationCompat.Builder(ctx, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_sys_download_done)
                .setContentTitle("Tuneget update available")
                .setContentText("Tuneget " + version
                        + " is ready. Tap to update inside the app.")
                .setStyle(new NotificationCompat.BigTextStyle().bigText(
                        "Tuneget " + version + " is ready. Tap to open "
                        + "the update screen and install it from inside "
                        + "Tuneget."))
                .setAutoCancel(true)
                .setContentIntent(pi);
        try {
            nm.notify(NOTIF_ID, b.build());
        } catch (SecurityException ignored) {
            // POST_NOTIFICATIONS not granted (Android 13+): stay silent,
            // the in-app card still shows on next launch.
        }
    }

    /** (Re)schedule the best-effort periodic check from saved settings. */
    public static void schedule(Context ctx) {
        SharedPreferences p = prefs(ctx);
        AlarmManager am = (AlarmManager)
                ctx.getSystemService(Context.ALARM_SERVICE);
        if (am == null) return;
        Intent i = new Intent(ctx, UpdateCheckReceiver.class);
        PendingIntent pi = PendingIntent.getBroadcast(
                ctx, ALARM_CODE, i,
                PendingIntent.FLAG_UPDATE_CURRENT
                        | PendingIntent.FLAG_IMMUTABLE);
        am.cancel(pi);
        boolean auto = p.getBoolean("auto_check", true);
        int hours = p.getInt("interval_hours", 24);
        if (!auto || hours <= 0) return;
        long interval = Math.max(1, hours) * 3600_000L;
        // Inexact repeating: no exact-alarm permission, battery friendly,
        // Android may defer it -- documented in Settings.
        am.setInexactRepeating(AlarmManager.RTC_WAKEUP,
                System.currentTimeMillis() + interval, interval, pi);
    }
}
