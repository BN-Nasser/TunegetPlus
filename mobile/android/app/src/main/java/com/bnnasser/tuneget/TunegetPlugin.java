package com.bnnasser.tuneget;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.provider.Settings;

import androidx.activity.result.ActivityResult;
import androidx.core.content.FileProvider;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.ActivityCallback;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.yausername.ffmpeg.FFmpeg;
import com.yausername.youtubedl_android.YoutubeDL;
import com.yausername.youtubedl_android.YoutubeDLException;
import com.yausername.youtubedl_android.YoutubeDLRequest;
import com.yausername.youtubedl_android.mapper.VideoInfo;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * On-device engine: yt-dlp + ffmpeg (youtubedl-android), the same engine
 * family as Tuneget+ desktop. Nothing is uploaded.
 *
 * Storage: the user picks the base folder FIRST (Spotify tab / Settings)
 * and it is saved persistently. Default is Downloads/Tuneget; a folder
 * chosen with Android's document picker (SAF tree URI, persisted
 * permission) is honored by downloading to app staging and moving the
 * finished file into the chosen tree -- yt-dlp itself needs a real
 * filesystem path, so it can never write to a SAF URI directly.
 * Every playlist downloads into its own subfolder of the base, named
 * after the playlist and editable before AND while downloading.
 */
@CapacitorPlugin(name = "Tuneget")
public class TunegetPlugin extends Plugin {

    private final ExecutorService pool = Executors.newFixedThreadPool(3);
    private volatile boolean engineReady = false;
    private volatile boolean updateCancel = false;

    /**
     * playlistId -> current folder name. A rename while downloading
     * updates this, so queued tracks and the track in flight (moved on
     * finish) all land in the new folder; completed files are moved by
     * renamePlaylistFolder itself.
     */
    private final ConcurrentHashMap<String, String> playlistFolder =
            new ConcurrentHashMap<>();

    private synchronized void ensureEngine() throws YoutubeDLException {
        if (engineReady) return;
        Context ctx = getContext();
        YoutubeDL.getInstance().init(ctx);
        FFmpeg.getInstance().init(ctx);
        engineReady = true;
    }

    // ------------------------------------------------------------------
    // Base storage folder: chosen first, saved, changeable anytime
    // ------------------------------------------------------------------
    private SharedPreferences storagePrefs() {
        return getContext().getSharedPreferences(
                "tuneget_storage", Context.MODE_PRIVATE);
    }

    /** SAF tree URI the user picked, or null for the default folder. */
    private Uri baseTreeUri() {
        String s = storagePrefs().getString("base_tree_uri", "");
        return s == null || s.isEmpty() ? null : Uri.parse(s);
    }

    /** Human label of the saved base, e.g. "Downloads/Tuneget". */
    private String baseLabel() {
        String label = storagePrefs().getString("base_label", "");
        return label == null || label.isEmpty()
                ? "Downloads/Tuneget" : label;
    }

    /** Default base on the real filesystem (Downloads/Tuneget). */
    private File defaultBaseDir() {
        File base = Environment.getExternalStoragePublicDirectory(
                Environment.DIRECTORY_DOWNLOADS);
        File dir = new File(base, "Tuneget");
        if (!dir.exists() && !dir.mkdirs()) {
            dir = new File(getContext().getExternalFilesDir(null),
                    "Tuneget");
            dir.mkdirs();
        }
        return dir;
    }

    private File downloadDir(String folder) {
        return defaultBaseDir();
    }

    /** App-private staging yt-dlp writes to when the base is a SAF tree. */
    private File stagingDir(String jobId) {
        File root = getContext().getExternalFilesDir(
                Environment.DIRECTORY_DOWNLOADS);
        if (root == null) root = getContext().getFilesDir();
        File dir = new File(new File(root, ".tuneget-staging"),
                SpotifyLogic.sanitizeFolderName(jobId));
        dir.mkdirs();
        return dir;
    }

    private JSObject storageInfo() {
        JSObject r = new JSObject();
        Uri tree = baseTreeUri();
        r.put("label", baseLabel());
        r.put("isDefault", tree == null);
        r.put("path", tree == null
                ? defaultBaseDir().getAbsolutePath() : tree.toString());
        return r;
    }

    @PluginMethod
    public void getStorage(PluginCall call) {
        call.resolve(storageInfo());
    }

    @PluginMethod
    public void resetStorage(PluginCall call) {
        Uri tree = baseTreeUri();
        if (tree != null) {
            try {
                getContext().getContentResolver()
                        .releasePersistableUriPermission(tree,
                                Intent.FLAG_GRANT_READ_URI_PERMISSION
                                        | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            } catch (Exception ignored) { }
        }
        storagePrefs().edit().remove("base_tree_uri")
                .remove("base_label").apply();
        call.resolve(storageInfo());
    }

    /**
     * Real Android folder picker (SAF). The choice is saved with a
     * persisted permission, so it survives restarts and can be changed
     * anytime; cancelling keeps the previous folder.
     */
    @PluginMethod
    public void pickFolder(PluginCall call) {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION
                | Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(call, intent, "pickFolderResult");
    }

    @ActivityCallback
    private void pickFolderResult(PluginCall call, ActivityResult result) {
        if (call == null) return;
        Intent data = result == null ? null : result.getData();
        if (result == null
                || result.getResultCode() != Activity.RESULT_OK
                || data == null || data.getData() == null) {
            JSObject r = storageInfo();
            r.put("cancelled", true);
            call.resolve(r);
            return;
        }
        Uri tree = data.getData();
        try {
            int flags = data.getFlags()
                    & (Intent.FLAG_GRANT_READ_URI_PERMISSION
                            | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            getContext().getContentResolver()
                    .takePersistableUriPermission(tree, flags);
        } catch (Exception ignored) { }
        storagePrefs().edit()
                .putString("base_tree_uri", tree.toString())
                .putString("base_label", treeLabel(tree))
                .apply();
        call.resolve(storageInfo());
    }

    /** "primary:Music/My Playlists" -> "Music/My Playlists". */
    private String treeLabel(Uri tree) {
        try {
            String docId = DocumentsContract.getTreeDocumentId(tree);
            int colon = docId.indexOf(':');
            String path = colon >= 0 ? docId.substring(colon + 1) : docId;
            if (path.isEmpty()) {
                String volume = colon > 0
                        ? docId.substring(0, colon) : "Storage";
                return "primary".equals(volume)
                        ? "Internal storage" : volume;
            }
            return path;
        } catch (Exception e) {
            return "Chosen folder";
        }
    }

    // ---- SAF tree helpers (children, create, copy in, rename) ----
    private Uri treeRootDoc(Uri tree) {
        return DocumentsContract.buildDocumentUriUsingTree(tree,
                DocumentsContract.getTreeDocumentId(tree));
    }

    /** Child document URI by display name under a tree parent, or null. */
    private Uri findChild(Uri tree, String parentDocId, String name) {
        ContentResolver cr = getContext().getContentResolver();
        Uri children = DocumentsContract
                .buildChildDocumentsUriUsingTree(tree, parentDocId);
        try (Cursor c = cr.query(children, new String[]{
                DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                DocumentsContract.Document.COLUMN_DISPLAY_NAME},
                null, null, null)) {
            if (c == null) return null;
            while (c.moveToNext()) {
                if (name.equalsIgnoreCase(c.getString(1))) {
                    return DocumentsContract
                            .buildDocumentUriUsingTree(tree, c.getString(0));
                }
            }
        } catch (Exception ignored) { }
        return null;
    }

    /** Find-or-create a subfolder document under the tree root. */
    private Uri ensureTreeSubfolder(Uri tree, String name) throws Exception {
        String rootId = DocumentsContract.getTreeDocumentId(tree);
        Uri found = findChild(tree, rootId, name);
        if (found != null) return found;
        return DocumentsContract.createDocument(
                getContext().getContentResolver(), treeRootDoc(tree),
                DocumentsContract.Document.MIME_TYPE_DIR, name);
    }

    private static String mimeOf(String fileName) {
        String n = fileName.toLowerCase();
        if (n.endsWith(".mp3")) return "audio/mpeg";
        if (n.endsWith(".m4a")) return "audio/mp4";
        if (n.endsWith(".opus") || n.endsWith(".ogg")) return "audio/ogg";
        if (n.endsWith(".flac")) return "audio/flac";
        if (n.endsWith(".wav")) return "audio/wav";
        if (n.endsWith(".mp4")) return "video/mp4";
        if (n.endsWith(".webm")) return "video/webm";
        if (n.endsWith(".mkv")) return "video/x-matroska";
        return "application/octet-stream";
    }

    /** Copy one finished file into a tree subfolder; returns its name. */
    private String copyIntoTree(Uri tree, String subfolder, File src)
            throws Exception {
        ContentResolver cr = getContext().getContentResolver();
        Uri dir = subfolder == null || subfolder.isEmpty()
                ? treeRootDoc(tree) : ensureTreeSubfolder(tree, subfolder);
        String name = src.getName();
        String dirId = DocumentsContract.getDocumentId(dir);
        if (findChild(tree, dirId, name) != null) {
            int dot = name.lastIndexOf('.');
            String stem = dot > 0 ? name.substring(0, dot) : name;
            String ext = dot > 0 ? name.substring(dot) : "";
            for (int i = 2; ; i++) {
                String cand = stem + " (" + i + ")" + ext;
                if (findChild(tree, dirId, cand) == null) {
                    name = cand;
                    break;
                }
            }
        }
        Uri doc = DocumentsContract.createDocument(
                cr, dir, mimeOf(name), name);
        if (doc == null) throw new Exception("Could not create file");
        try (InputStream in = new FileInputStream(src);
             OutputStream out = cr.openOutputStream(doc)) {
            if (out == null) throw new Exception("Could not open file");
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
        }
        return name;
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

    /**
     * Spotify playlist/album/track preview from Spotify's public embed
     * page (same source desktop preview_fast uses; no account, no
     * spotdl -- spotdl is a Python program and cannot run on Android).
     * Returns name, cover and the track list the embed exposes (up to
     * ~100 tracks; {@code capped} says so honestly when it hits that).
     * Downloads then match each track's audio on-device with yt-dlp.
     */
    @PluginMethod
    public void spotifyPreview(PluginCall call) {
        String url = call.getString("url", "");
        pool.execute(() -> {
            try {
                String[] parsed = SpotifyLogic.parseSpotify(url);
                if (parsed == null) {
                    // spotify.link short link: follow its redirect.
                    String resolved = resolveRedirect(url);
                    parsed = SpotifyLogic.parseSpotify(resolved);
                    if (parsed == null) {
                        throw new Exception("Not a Spotify link");
                    }
                }
                String kind = parsed[0], id = parsed[1];
                String html = httpGet("https://open.spotify.com/embed/"
                        + kind + "/" + id);
                Matcher m = Pattern.compile(
                        "<script id=\"__NEXT_DATA__\""
                                + " type=\"application/json\">(.*?)</script>",
                        Pattern.DOTALL).matcher(html);
                if (!m.find()) {
                    throw new Exception(
                            "Spotify preview unavailable (private?)");
                }
                JSONObject data = new JSONObject(m.group(1));
                JSONObject entity = findObject(data, "entity");
                JSONArray trackList = entity == null ? null
                        : entity.optJSONArray("trackList");
                if (trackList == null) {
                    JSONArray found = findArray(data, "trackList");
                    trackList = found == null ? new JSONArray() : found;
                }
                JSONArray entries = new JSONArray();
                for (int i = 0; i < trackList.length(); i++) {
                    JSONObject t = trackList.optJSONObject(i);
                    if (t == null) continue;
                    String uri = t.optString("uri", "");
                    String tid = uri.contains(":")
                            ? uri.substring(uri.lastIndexOf(':') + 1) : "";
                    JSONObject e = new JSONObject();
                    e.put("index", i + 1);
                    e.put("title", t.optString("title", ""));
                    e.put("artist", t.optString("subtitle", ""));
                    e.put("duration",
                            Math.round(t.optLong("duration", 0) / 1000.0));
                    e.put("url", tid.isEmpty() ? url
                            : SpotifyLogic.canonicalUrl("track", tid));
                    entries.put(e);
                }
                String name = entity == null ? ""
                        : entity.optString("name",
                                entity.optString("title", ""));
                if (name.isEmpty()) name = findString(data, "name");
                String cover = "";
                JSONObject coverArt = entity == null ? null
                        : entity.optJSONObject("coverArt");
                if (coverArt == null) {
                    coverArt = findObject(data, "coverArt");
                }
                if (coverArt != null) {
                    JSONArray sources = coverArt.optJSONArray("sources");
                    if (sources != null && sources.length() > 0) {
                        // Widest source is usually last.
                        cover = sources.getJSONObject(sources.length() - 1)
                                .optString("url", "");
                    }
                }
                if (entries.length() == 0 && "track".equals(kind)) {
                    JSONObject e = new JSONObject();
                    e.put("index", 1);
                    e.put("title", name);
                    e.put("artist", findString(data, "subtitle"));
                    e.put("duration", 0);
                    e.put("url", SpotifyLogic.canonicalUrl(kind, id));
                    entries.put(e);
                }
                JSONObject o = new JSONObject();
                o.put("name", name.isEmpty() ? "Spotify" : name);
                o.put("kind", kind);
                o.put("id", id);
                o.put("url", SpotifyLogic.canonicalUrl(kind, id));
                o.put("thumbnail", cover);
                o.put("count", entries.length());
                o.put("capped", entries.length() >= 100);
                o.put("entries", entries);
                JSObject r = new JSObject();
                r.put("json", o.toString());
                call.resolve(r);
            } catch (Exception e) {
                call.reject(e.getMessage());
            }
        });
    }

    private String httpGet(String url) throws Exception {
        HttpURLConnection c = (HttpURLConnection)
                new URL(url).openConnection();
        c.setInstanceFollowRedirects(true);
        c.setRequestProperty("User-Agent", "Mozilla/5.0");
        c.setConnectTimeout(20000);
        c.setReadTimeout(30000);
        try (BufferedReader br = new BufferedReader(new InputStreamReader(
                c.getInputStream(), StandardCharsets.UTF_8))) {
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = br.readLine()) != null) sb.append(line);
            return sb.toString();
        } finally {
            c.disconnect();
        }
    }

    private String resolveRedirect(String url) {
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(url).openConnection();
            c.setInstanceFollowRedirects(false);
            c.setRequestProperty("User-Agent", "Mozilla/5.0");
            c.setConnectTimeout(15000);
            String loc = c.getHeaderField("Location");
            return loc == null ? url : loc;
        } catch (Exception e) {
            return url;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    private static JSONObject findObject(Object o, String key) {
        if (o instanceof JSONObject) {
            JSONObject j = (JSONObject) o;
            JSONObject v = j.optJSONObject(key);
            if (v != null) return v;
            java.util.Iterator<String> keys = j.keys();
            while (keys.hasNext()) {
                JSONObject r = findObject(j.opt(keys.next()), key);
                if (r != null) return r;
            }
        } else if (o instanceof JSONArray) {
            JSONArray a = (JSONArray) o;
            for (int i = 0; i < a.length(); i++) {
                JSONObject r = findObject(a.opt(i), key);
                if (r != null) return r;
            }
        }
        return null;
    }

    private static JSONArray findArray(Object o, String key) {
        if (o instanceof JSONObject) {
            JSONObject j = (JSONObject) o;
            JSONArray v = j.optJSONArray(key);
            if (v != null) return v;
            java.util.Iterator<String> keys = j.keys();
            while (keys.hasNext()) {
                JSONArray r = findArray(j.opt(keys.next()), key);
                if (r != null) return r;
            }
        } else if (o instanceof JSONArray) {
            JSONArray a = (JSONArray) o;
            for (int i = 0; i < a.length(); i++) {
                JSONArray r = findArray(a.opt(i), key);
                if (r != null) return r;
            }
        }
        return null;
    }

    private static String findString(Object o, String key) {
        if (o instanceof JSONObject) {
            JSONObject j = (JSONObject) o;
            String v = j.optString(key, "");
            if (!v.isEmpty()) return v;
            java.util.Iterator<String> keys = j.keys();
            while (keys.hasNext()) {
                String r = findString(j.opt(keys.next()), key);
                if (!r.isEmpty()) return r;
            }
        } else if (o instanceof JSONArray) {
            JSONArray a = (JSONArray) o;
            for (int i = 0; i < a.length(); i++) {
                String r = findString(a.opt(i), key);
                if (!r.isEmpty()) return r;
            }
        }
        return "";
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

    /**
     * Download one item. Extra options beyond the original contract:
     *  - subfolder: playlist folder inside the saved base (sanitized
     *    here again -- JS input is never trusted with a path)
     *  - playlistId: rename registry key; if the folder is renamed
     *    while this track downloads, the finished file is placed in
     *    the NEW folder, never left behind in the old one
     *  - fileTitle: exact output file stem (Spotify "Artist - Title")
     * A ytsearch1: URL (Spotify track matched on-device) is a normal
     * yt-dlp search download.
     */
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
        String playlistId = call.getString("playlistId", "");
        String subRaw = call.getString("subfolder", "");
        String startSub = subRaw == null || subRaw.trim().isEmpty()
                ? "" : SpotifyLogic.sanitizeFolderName(subRaw);
        if (!playlistId.isEmpty() && !startSub.isEmpty()) {
            // A rename that already happened wins over a stale queue.
            startSub = playlistFolder.getOrDefault(playlistId, startSub);
            playlistFolder.put(playlistId, startSub);
        }
        final String subAtStart = startSub;
        String fileTitle = call.getString("fileTitle", "");
        pool.execute(() -> {
            File workDir = null;
            try {
                ensureEngine();
                Uri tree = baseTreeUri();
                if (tree != null) {
                    workDir = stagingDir(id);
                } else {
                    workDir = subAtStart.isEmpty() ? defaultBaseDir()
                            : new File(defaultBaseDir(), subAtStart);
                    workDir.mkdirs();
                }
                Set<String> before = fileNames(workDir);
                YoutubeDLRequest req = new YoutubeDLRequest(url);
                String stem = fileTitle == null
                        || fileTitle.trim().isEmpty()
                        ? "%(title)s"
                        : SpotifyLogic.sanitizeFolderName(fileTitle)
                                .replace("%", "%%");
                req.addOption("-o", new File(workDir,
                        stem + ".%(ext)s").getAbsolutePath());
                req.addOption("--no-mtime");
                req.addOption("--no-playlist");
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
                    setWidgetStatus("Downloading\u2026 "
                            + Math.round(progress) + "%");
                    return null;
                });
                // Place the finished file(s): the CURRENT playlist
                // folder name (a rename mid-download applies here).
                String finalSub = playlistId.isEmpty() ? subAtStart
                        : playlistFolder.getOrDefault(playlistId,
                                subAtStart);
                List<File> fresh = new ArrayList<>();
                File[] now = workDir.listFiles();
                if (now != null) {
                    for (File f : now) {
                        if (f.isFile() && !before.contains(f.getName())
                                && !SpotifyLogic.isTempFile(f.getName())) {
                            fresh.add(f);
                        }
                    }
                }
                String placedIn = baseLabel()
                        + (finalSub.isEmpty() ? "" : "/" + finalSub);
                String warning = "";
                List<String> placedNames = new ArrayList<>();
                if (tree != null) {
                    try {
                        for (File f : fresh) {
                            placedNames.add(copyIntoTree(
                                    tree, finalSub, f));
                            f.delete();
                        }
                    } catch (Exception copyError) {
                        // Chosen folder unreachable (permission revoked,
                        // card removed): keep the download safe in the
                        // default base and say so -- never lose the file.
                        File fallback = finalSub.isEmpty()
                                ? defaultBaseDir()
                                : new File(defaultBaseDir(), finalSub);
                        fallback.mkdirs();
                        for (File f : fresh) {
                            File dest = SpotifyLogic.uniqueFile(
                                    fallback, f.getName());
                            if (f.renameTo(dest)) {
                                placedNames.add(dest.getName());
                            }
                        }
                        placedIn = "Downloads/Tuneget"
                                + (finalSub.isEmpty()
                                        ? "" : "/" + finalSub);
                        warning = "Chosen folder unavailable ("
                                + copyError.getMessage()
                                + "); saved in " + placedIn;
                    }
                    String[] left = workDir.list();
                    if (left != null && left.length == 0) {
                        workDir.delete();
                    }
                } else if (!finalSub.equals(subAtStart)) {
                    File destDir = finalSub.isEmpty() ? defaultBaseDir()
                            : new File(defaultBaseDir(), finalSub);
                    destDir.mkdirs();
                    for (File f : fresh) {
                        File dest = SpotifyLogic.uniqueFile(
                                destDir, f.getName());
                        if (f.renameTo(dest)) {
                            placedNames.add(dest.getName());
                        } else {
                            placedNames.add(f.getName());
                        }
                    }
                    String[] left = workDir.list();
                    if (left != null && left.length == 0) {
                        workDir.delete();
                    }
                } else {
                    for (File f : fresh) placedNames.add(f.getName());
                }
                setWidgetStatus("Done \u2014 saved in " + placedIn);
                JSObject r = new JSObject();
                r.put("folder", placedIn);
                r.put("subfolder", finalSub);
                r.put("file", placedNames.isEmpty()
                        ? "" : placedNames.get(0));
                if (!warning.isEmpty()) r.put("warning", warning);
                call.resolve(r);
            } catch (Exception e) {
                call.reject(e.getMessage());
            }
        });
    }

    private static Set<String> fileNames(File dir) {
        Set<String> names = new HashSet<>();
        String[] list = dir == null ? null : dir.list();
        if (list != null) {
            for (String n : list) names.add(n);
        }
        return names;
    }

    /**
     * Rename a playlist folder BEFORE or WHILE downloading:
     *  - queued tracks read the new name when they start (JS) and the
     *    native registry makes even a stale queued call land correctly
     *  - the track in flight cannot move mid-write, so it is placed
     *    into the new folder the moment it finishes (see download())
     *  - already-downloaded files are moved now (plain folder) or the
     *    folder document is renamed/moved (chosen SAF folder)
     * Reports exactly what moved; nothing is faked.
     */
    @PluginMethod
    public void renamePlaylistFolder(PluginCall call) {
        String playlistId = call.getString("playlistId", "");
        String from = SpotifyLogic.sanitizeFolderName(
                call.getString("from", ""));
        String to = SpotifyLogic.sanitizeFolderName(
                call.getString("to", ""));
        if (!playlistId.isEmpty()) playlistFolder.put(playlistId, to);
        pool.execute(() -> {
            JSObject r = new JSObject();
            r.put("from", from);
            r.put("to", to);
            try {
                if (from.equals(to)) {
                    r.put("moved", 0);
                    r.put("skippedActive", 0);
                    call.resolve(r);
                    return;
                }
                Uri tree = baseTreeUri();
                if (tree == null) {
                    SpotifyLogic.MoveResult mr = SpotifyLogic.moveCompleted(
                            new File(defaultBaseDir(), from),
                            new File(defaultBaseDir(), to));
                    r.put("moved", mr.moved);
                    r.put("skippedActive", mr.skippedActive);
                    r.put("failed", mr.failed);
                } else {
                    String rootId = DocumentsContract
                            .getTreeDocumentId(tree);
                    Uri oldDoc = findChild(tree, rootId, from);
                    if (oldDoc == null) {
                        // Nothing downloaded into it yet; the new name
                        // is simply used from now on.
                        r.put("moved", 0);
                        r.put("skippedActive", 0);
                    } else if (findChild(tree, rootId, to) == null
                            && Build.VERSION.SDK_INT
                                    >= Build.VERSION_CODES.LOLLIPOP) {
                        Uri renamed = DocumentsContract.renameDocument(
                                getContext().getContentResolver(),
                                oldDoc, to);
                        r.put("moved", renamed != null ? -1 : 0);
                        r.put("renamedFolder", renamed != null);
                        r.put("skippedActive", 0);
                    } else {
                        // Target exists: move children into it.
                        Uri target = ensureTreeSubfolder(tree, to);
                        String oldId = DocumentsContract
                                .getDocumentId(oldDoc);
                        String targetId = DocumentsContract
                                .getDocumentId(target);
                        int moved = 0;
                        ContentResolver cr =
                                getContext().getContentResolver();
                        Uri children = DocumentsContract
                                .buildChildDocumentsUriUsingTree(
                                        tree, oldId);
                        List<String> childIds = new ArrayList<>();
                        try (Cursor c = cr.query(children, new String[]{
                                DocumentsContract.Document
                                        .COLUMN_DOCUMENT_ID},
                                null, null, null)) {
                            if (c != null) {
                                while (c.moveToNext()) {
                                    childIds.add(c.getString(0));
                                }
                            }
                        }
                        for (String childId : childIds) {
                            Uri child = DocumentsContract
                                    .buildDocumentUriUsingTree(
                                            tree, childId);
                            if (Build.VERSION.SDK_INT
                                    >= Build.VERSION_CODES.N) {
                                DocumentsContract.moveDocument(cr, child,
                                        oldDoc, target);
                                moved++;
                            }
                        }
                        if (moved == childIds.size()) {
                            DocumentsContract.deleteDocument(cr, oldDoc);
                        }
                        r.put("moved", moved);
                        r.put("skippedActive", 0);
                        r.put("targetFolder", targetId);
                    }
                }
                r.put("folder", baseLabel() + "/" + to);
                call.resolve(r);
            } catch (Exception e) {
                // Registry already updated: queued + in-flight tracks
                // still land in the new folder; only moving the
                // completed files failed, and the UI must say so.
                r.put("moved", 0);
                r.put("error", e.getMessage());
                call.resolve(r);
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
