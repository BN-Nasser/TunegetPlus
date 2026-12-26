package com.bnnasser.tuneget;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.Settings;

import androidx.core.content.FileProvider;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.yausername.ffmpeg.FFmpeg;
import com.yausername.youtubedl_android.YoutubeDL;
import com.yausername.youtubedl_android.YoutubeDLException;
import com.yausername.youtubedl_android.YoutubeDLRequest;
import com.yausername.youtubedl_android.mapper.VideoInfo;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * On-device engine: yt-dlp + ffmpeg (youtubedl-android), the same engine
 * family as Tuneget+ desktop. Nothing is uploaded; downloads land in
 * Downloads/Tuneget (app external files fallback on scoped storage).
 */
@CapacitorPlugin(name = "Tuneget")
public class TunegetPlugin extends Plugin {

    private final ExecutorService pool = Executors.newFixedThreadPool(3);
    private volatile boolean engineReady = false;
    private volatile boolean updateCancel = false;

    private synchronized void ensureEngine() throws YoutubeDLException {
        if (engineReady) return;
        Context ctx = getContext();
        YoutubeDL.getInstance().init(ctx);
        FFmpeg.getInstance().init(ctx);
        engineReady = true;
    }

    private File downloadDir(String folder) {
        File base = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        File dir = new File(base, "Tuneget");
        if (!dir.exists() && !dir.mkdirs()) {
            dir = new File(getContext().getExternalFilesDir(null), "Tuneget");
            dir.mkdirs();
        }
        return dir;
    }

    @PluginMethod
    public void engineInfo(PluginCall call) {
        pool.execute(() -> {
            try {
                ensureEngine();
                JSObject r = new JSObject();
                r.put("version", "yt-dlp " + YoutubeDL.getInstance().version(getContext()) + " · ffmpeg");
                call.resolve(r);
            } catch (Exception e) {
                call.reject("Engine init failed: " + e.getMessage());
            }
        });
    }

    @PluginMethod
    public void preview(PluginCall call) {
        String url = call.getString("url", "");
        pool.execute(() -> {
            try {
                ensureEngine();
                VideoInfo info = YoutubeDL.getInstance().getInfo(url);
                JSONObject o = new JSONObject();
                o.put("title", info.getTitle());
                o.put("uploader", info.getUploader());
                o.put("duration", info.getDuration());
                o.put("thumbnail", info.getThumbnail());
                o.put("url", url);
                o.put("entries", new JSONArray());
                JSObject r = new JSObject();
                r.put("json", o.toString());
                call.resolve(r);
            } catch (Exception e) {
                call.reject(e.getMessage());
            }
        });
    }

    @PluginMethod
    public void search(PluginCall call) {
        String query = call.getString("query", "");
        pool.execute(() -> {
            try {
                ensureEngine();
                YoutubeDLRequest req = new YoutubeDLRequest("ytsearch15:" + query);
                req.addOption("--flat-playlist");
                req.addOption("--dump-json");
                String out = YoutubeDL.getInstance().execute(req).getOut();
                JSONArray arr = new JSONArray();
                for (String line : out.split("\n")) {
                    if (line.trim().isEmpty()) continue;
                    JSONObject v = new JSONObject(line);
                    JSONObject item = new JSONObject();
                    item.put("title", v.optString("title"));
                    item.put("channel", v.optString("channel", v.optString("uploader")));
                    item.put("duration", v.optInt("duration"));
                    item.put("url", v.optString("url", "https://www.youtube.com/watch?v=" + v.optString("id")));
                    JSONArray thumbs = v.optJSONArray("thumbnails");
                    if (thumbs != null && thumbs.length() > 0) {
                        item.put("thumb", thumbs.getJSONObject(thumbs.length() - 1).optString("url"));
                    }
                    arr.put(item);
                }
                JSObject r = new JSObject();
                r.put("json", arr.toString());
                call.resolve(r);
            } catch (Exception e) {
                call.reject(e.getMessage());
            }
        });
    }

    @PluginMethod
    public void download(PluginCall call) {
        String id = call.getString("id", "job");
        String url = call.getString("url", "");
        String mode = call.getString("mode", "video");
        String quality = call.getString("quality", "best");
        String fmt = call.getString("fmt", "mp3");
        String bitrate = call.getString("bitrate", "192");
        boolean subs = Boolean.TRUE.equals(call.getBoolean("subs", false));
        boolean sponsor = Boolean.TRUE.equals(call.getBoolean("sponsor", false));
        pool.execute(() -> {
            try {
                ensureEngine();
                File dir = downloadDir(call.getString("folder", ""));
                YoutubeDLRequest req = new YoutubeDLRequest(url);
                req.addOption("-o", new File(dir, "%(title)s.%(ext)s").getAbsolutePath());
                req.addOption("--no-mtime");
                req.addOption("--embed-metadata");
                req.addOption("--embed-thumbnail");
                if ("audio".equals(mode)) {
                    req.addOption("-x");
                    if (!"best".equals(fmt)) {
                        req.addOption("--audio-format", fmt);
                        req.addOption("--audio-quality", bitrate + "K");
                    }
                } else if (!"best".equals(quality)) {
                    req.addOption("-f", "bestvideo[height<=" + quality + "]+bestaudio/best[height<=" + quality + "]");
                    req.addOption("--merge-output-format", "mp4");
                } else {
                    req.addOption("-f", "bestvideo+bestaudio/best");
                    req.addOption("--merge-output-format", "mp4");
                }
                if (subs) {
                    req.addOption("--write-subs");
                    req.addOption("--sub-langs", "en,ar");
                    req.addOption("--embed-subs");
                }
                if (sponsor) req.addOption("--sponsorblock-remove", "sponsor");
                YoutubeDL.getInstance().execute(req, id, (progress, etaSeconds, line) -> {
                    JSObject ev = new JSObject();
                    ev.put("id", id);
                    ev.put("pct", progress);
                    ev.put("eta", etaSeconds > 0 ? etaSeconds + "s" : "");
                    notifyListeners("progress", ev);
                    setWidgetStatus("Downloading… "
                            + Math.round(progress) + "%");
                    return null;
                });
                setWidgetStatus("Done — saved in Downloads/Tuneget");
                JSObject r = new JSObject();
                r.put("folder", dir.getAbsolutePath());
                call.resolve(r);
            } catch (Exception e) {
                call.reject(e.getMessage());
            }
        });
    }

    @PluginMethod
    public void cancel(PluginCall call) {
        String id = call.getString("id", "");
        try {
            YoutubeDL.getInstance().destroyProcessById(id);
        } catch (Exception ignored) { }
        call.resolve();
    }

    @PluginMethod
    public void updateEngine(PluginCall call) {
        pool.execute(() -> {
            try {
                ensureEngine();
                YoutubeDL.UpdateStatus status =
                        YoutubeDL.getInstance().updateYoutubeDL(getContext(), YoutubeDL.UpdateChannel._STABLE);
                JSObject r = new JSObject();
                r.put("message", status == YoutubeDL.UpdateStatus.DONE
                        ? "Engine updated" : "Engine is up to date");
                call.resolve(r);
            } catch (Exception e) {
                call.reject(e.getMessage());
            }
        });
    }

    @PluginMethod
    public void pickFolder(PluginCall call) {
        // Folder choice is fixed to Downloads/Tuneget on Android scoped
        // storage; report it honestly instead of faking a picker.
        JSObject r = new JSObject();
        r.put("path", downloadDir("").getAbsolutePath());
        call.resolve(r);
    }


    // ------------------------------------------------------------------
    // In-app update (Tuneget itself) + widget
    // ------------------------------------------------------------------
    @PluginMethod
    public void getAppInfo(PluginCall call) {
        JSObject r = new JSObject();
        r.put("version", UpdateCheckReceiver.currentVersion(getContext()));
        r.put("platform", "android");
        SharedPreferences p = UpdateNotifier.prefs(getContext());
        r.put("lastCheck", p.getLong("last_check", 0));
        call.resolve(r);
    }

    @PluginMethod
    public void setUpdateSettings(PluginCall call) {
        SharedPreferences.Editor e =
                UpdateNotifier.prefs(getContext()).edit();
        if (call.getData().has("autoCheck")) {
            e.putBoolean("auto_check",
                    Boolean.TRUE.equals(call.getBoolean("autoCheck", true)));
        }
        if (call.getData().has("intervalHours")) {
            e.putInt("interval_hours",
                    call.getInt("intervalHours", 24));
        }
        if (call.getData().has("notify")) {
            e.putBoolean("notify",
                    Boolean.TRUE.equals(call.getBoolean("notify", true)));
        }
        if (call.getData().has("skippedVersion")) {
            e.putString("skipped_version",
                    call.getString("skippedVersion", ""));
        }
        e.apply();
        UpdateNotifier.schedule(getContext());
        call.resolve();
    }

    @PluginMethod
    public void notifyUpdate(PluginCall call) {
        String version = call.getString("version", "");
        UpdateNotifier.prefs(getContext()).edit()
                .putString("notified_version", version).apply();
        UpdateNotifier.notifyUpdate(getContext(), version);
        setWidgetStatus("Tuneget " + version + " update available");
        call.resolve();
    }

    @PluginMethod
    public void requestNotificationPermission(PluginCall call) {
        // Android 13+ runtime permission; Capacitor activity request.
        if (Build.VERSION.SDK_INT >= 33 && getActivity() != null) {
            getActivity().requestPermissions(
                    new String[]{"android.permission.POST_NOTIFICATIONS"},
                    4203);
        }
        call.resolve();
    }

    /** Download the update APK inside the app, with progress events. */
    @PluginMethod
    public void downloadUpdate(PluginCall call) {
        String url = call.getString("url", "");
        String name = call.getString("name", "tuneget-update.apk");
        if (!name.toLowerCase().endsWith(".apk")) name += ".apk";
        final String fileName = new File(name).getName();
        updateCancel = false;
        pool.execute(() -> {
            HttpURLConnection c = null;
            try {
                File dir = new File(getContext().getCacheDir(), "updates");
                if (!dir.exists()) dir.mkdirs();
                File out = new File(dir, fileName);
                File part = new File(dir, fileName + ".part");
                c = (HttpURLConnection) new URL(url).openConnection();
                c.setInstanceFollowRedirects(true);
                c.setRequestProperty("User-Agent", "Tuneget-Android");
                c.setConnectTimeout(20000);
                c.setReadTimeout(60000);
                if (c.getResponseCode() / 100 != 2) {
                    throw new Exception("Download failed: HTTP "
                            + c.getResponseCode());
                }
                long total = c.getContentLengthLong();
                long done = 0;
                try (InputStream in = c.getInputStream();
                     FileOutputStream fos = new FileOutputStream(part)) {
                    byte[] buf = new byte[65536];
                    int n;
                    while ((n = in.read(buf)) > 0) {
                        if (updateCancel) {
                            part.delete();
                            call.reject("cancelled");
                            return;
                        }
                        fos.write(buf, 0, n);
                        done += n;
                        JSObject ev = new JSObject();
                        ev.put("pct", total > 0
                                ? Math.round(done * 1000.0 / total) / 10.0
                                : 0);
                        ev.put("bytesDone", done);
                        ev.put("bytesTotal", total);
                        notifyListeners("updateProgress", ev);
                    }
                }
                if (out.exists()) out.delete();
                if (!part.renameTo(out)) {
                    throw new Exception("Could not save the update file");
                }
                JSObject r = new JSObject();
                r.put("path", out.getAbsolutePath());
                r.put("size", out.length());
                call.resolve(r);
            } catch (Exception e) {
                call.reject(e.getMessage());
            } finally {
                if (c != null) c.disconnect();
            }
        });
    }

    @PluginMethod
    public void cancelUpdateDownload(PluginCall call) {
        updateCancel = true;
        call.resolve();
    }

    /**
     * Hand the downloaded APK to the Android package installer.
     * If Android has not allowed Tuneget to install apps yet, open the
     * system setting for it and report needsPermission so the UI can
     * explain and retry -- never a fake silent install.
     */
    @PluginMethod
    public void installUpdate(PluginCall call) {
        String path = call.getString("path", "");
        File apk = new File(path);
        if (!apk.exists()) {
            call.reject("Update file not found -- download it first");
            return;
        }
        Context ctx = getContext();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                && !ctx.getPackageManager()
                        .canRequestPackageInstalls()) {
            Intent settings = new Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:" + ctx.getPackageName()));
            settings.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(settings);
            JSObject r = new JSObject();
            r.put("needsPermission", true);
            call.resolve(r);
            return;
        }
        Uri uri = FileProvider.getUriForFile(ctx,
                ctx.getPackageName() + ".fileprovider", apk);
        Intent install = new Intent(Intent.ACTION_VIEW);
        install.setDataAndType(uri,
                "application/vnd.android.package-archive");
        install.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION
                | Intent.FLAG_ACTIVITY_NEW_TASK);
        ctx.startActivity(install);
        JSObject r = new JSObject();
        r.put("needsPermission", false);
        r.put("installing", true);
        call.resolve(r);
    }

    @PluginMethod
    public void setWidgetStatus(PluginCall call) {
        setWidgetStatus(call.getString("text", ""));
        call.resolve();
    }

    void setWidgetStatus(String text) {
        try {
            UpdateNotifier.prefs(getContext()).edit()
                    .putString("widget_status", text).apply();
            TunegetWidgetProvider.updateAll(getContext());
        } catch (Exception ignored) { }
    }

    void emitRoute(String route) {
        JSObject ev = new JSObject();
        ev.put("route", route);
        notifyListeners("route", ev);
        if ("update".equals(route)) notifyListeners("openUpdate", ev);
    }

    void emitSharedUrl(String url) {
        JSObject ev = new JSObject();
        ev.put("url", url);
        notifyListeners("sharedUrl", ev);
    }
}
