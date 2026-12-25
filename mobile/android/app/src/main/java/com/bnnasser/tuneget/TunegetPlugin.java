package com.bnnasser.tuneget;

import android.content.Context;
import android.os.Environment;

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
                    return null;
                });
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

    void emitSharedUrl(String url) {
        JSObject ev = new JSObject();
        ev.put("url", url);
        notifyListeners("sharedUrl", ev);
    }
}
