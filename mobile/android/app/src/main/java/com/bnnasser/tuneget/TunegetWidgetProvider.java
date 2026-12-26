package com.bnnasser.tuneget;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.widget.RemoteViews;

/**
 * Home-screen widget: paste a link, search, queue status.
 * Taps open Tuneget on the matching screen via tuneget:// deep links.
 * Status text comes from SharedPreferences (written by the plugin as
 * downloads progress/finish, and by the update checker).
 */
public class TunegetWidgetProvider extends AppWidgetProvider {

    @Override
    public void onUpdate(Context ctx, AppWidgetManager mgr, int[] ids) {
        for (int id : ids) mgr.updateAppWidget(id, buildViews(ctx));
    }

    public static void updateAll(Context ctx) {
        AppWidgetManager mgr = AppWidgetManager.getInstance(ctx);
        int[] ids = mgr.getAppWidgetIds(
                new ComponentName(ctx, TunegetWidgetProvider.class));
        for (int id : ids) mgr.updateAppWidget(id, buildViews(ctx));
    }

    static RemoteViews buildViews(Context ctx) {
        RemoteViews v = new RemoteViews(ctx.getPackageName(),
                R.layout.widget_tuneget);
        SharedPreferences p = UpdateNotifier.prefs(ctx);
        String status = p.getString("widget_status", "");
        v.setTextViewText(R.id.widget_status,
                status == null || status.isEmpty()
                        ? "Paste a link to start downloading" : status);
        v.setOnClickPendingIntent(R.id.widget_paste,
                openIntent(ctx, "tuneget://paste", 11));
        v.setOnClickPendingIntent(R.id.widget_search,
                openIntent(ctx, "tuneget://search", 12));
        v.setOnClickPendingIntent(R.id.widget_queue,
                openIntent(ctx, "tuneget://queue", 13));
        v.setOnClickPendingIntent(R.id.widget_root,
                openIntent(ctx, "tuneget://download", 14));
        return v;
    }

    private static PendingIntent openIntent(Context ctx, String uri,
                                            int code) {
        Intent i = new Intent(ctx, MainActivity.class);
        i.setAction(Intent.ACTION_VIEW);
        i.setData(Uri.parse(uri));
        i.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP
                | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        return PendingIntent.getActivity(ctx, code, i,
                PendingIntent.FLAG_UPDATE_CURRENT
                        | PendingIntent.FLAG_IMMUTABLE);
    }
}
