package com.bnnasser.tuneget;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * Background app-update check (alarm + boot). Fetches the latest GitHub
 * Release, compares semver, and posts one notification per new version
 * (respecting skip). Silent on any network failure.
 */
public class UpdateCheckReceiver extends BroadcastReceiver {
    static final String RELEASES_API =
            "https://api.github.com/repos/BN-Nasser/TunegetPlus/releases/latest";

    @Override
    public void onReceive(Context ctx, Intent intent) {
        if (Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) {
            UpdateNotifier.schedule(ctx);
            return;
        }
        final PendingResult pending = goAsync();
        new Thread(() -> {
            try { check(ctx); } catch (Exception ignored) { }
            pending.finish();
        }).start();
    }

    static void check(Context ctx) throws Exception {
        SharedPreferences p = UpdateNotifier.prefs(ctx);
        if (!p.getBoolean("auto_check", true)) return;
        HttpURLConnection c = (HttpURLConnection)
                new URL(RELEASES_API).openConnection();
        c.setRequestProperty("User-Agent", "Tuneget-Android");
        c.setRequestProperty("Accept", "application/vnd.github+json");
        c.setConnectTimeout(10000);
        c.setReadTimeout(10000);
        if (c.getResponseCode() != 200) return;
        StringBuilder sb = new StringBuilder();
        try (BufferedReader r = new BufferedReader(new InputStreamReader(
                c.getInputStream(), StandardCharsets.UTF_8))) {
            String line;
            while ((line = r.readLine()) != null) sb.append(line);
        }
        JSONObject rel = new JSONObject(sb.toString());
        String latest = UpdateLogic.versionFromTag(rel.optString("tag_name"));
        String current = currentVersion(ctx);
        p.edit().putLong("last_check", System.currentTimeMillis())
                .putString("latest_seen", latest).apply();
        if (!UpdateLogic.isNewer(latest, current)) return;
        // Only notify when the release actually carries an APK.
        JSONArray assets = rel.optJSONArray("assets");
        String[] names = new String[assets == null ? 0 : assets.length()];
        for (int i = 0; i < names.length; i++) {
            names[i] = assets.getJSONObject(i).optString("name");
        }
        if (UpdateLogic.pickApkIndex(names) < 0) return;
        String skipped = p.getString("skipped_version", "");
        if (!skipped.isEmpty()
                && UpdateLogic.compareVersions(skipped, latest) >= 0) return;
        if (latest.equals(p.getString("notified_version", ""))) return;
        if (!p.getBoolean("notify", true)) return;
        p.edit().putString("notified_version", latest).apply();
        UpdateNotifier.notifyUpdate(ctx, latest);
    }

    static String currentVersion(Context ctx) {
        try {
            PackageInfo info = ctx.getPackageManager()
                    .getPackageInfo(ctx.getPackageName(), 0);
            return info.versionName == null ? "0.0.0" : info.versionName;
        } catch (Exception e) {
            return "0.0.0";
        }
    }
}
