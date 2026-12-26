package com.bnnasser.tuneget;

import java.io.File;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pure Spotify / playlist-folder logic (unit-tested, no Android deps):
 * link parsing, folder-name sanitizing (traversal-proof), de-duplication
 * and moving already-downloaded files when a playlist folder is renamed
 * mid-download. Mirrored by the JS logic block in www/index.html --
 * keep both in sync.
 */
public final class SpotifyLogic {
    private SpotifyLogic() {}

    private static final Pattern SPOTIFY = Pattern.compile(
            "open\\.spotify\\.com/(?:intl-[a-zA-Z-]+/)?"
                    + "(playlist|album|track|artist)/([A-Za-z0-9]+)");
    private static final Pattern ANY_URL = Pattern.compile(
            "(?:https?://)?(?:open\\.spotify\\.com|spotify\\.link)"
                    + "/[^\\s\"'<>]+|spotify:(?:playlist|album|track|artist)"
                    + ":[A-Za-z0-9]+");
    private static final Pattern URI_FORM = Pattern.compile(
            "spotify:(playlist|album|track|artist):([A-Za-z0-9]+)");

    /** {kind, id} for a Spotify URL/URI, or null when not Spotify. */
    public static String[] parseSpotify(String url) {
        if (url == null) return null;
        Matcher m = SPOTIFY.matcher(url.trim());
        if (m.find()) return new String[]{m.group(1), m.group(2)};
        m = URI_FORM.matcher(url.trim());
        if (m.find()) return new String[]{m.group(1), m.group(2)};
        return null;
    }

    public static boolean isSpotify(String url) {
        return parseSpotify(url) != null;
    }

    /** Canonical https URL for a parsed {kind, id}. */
    public static String canonicalUrl(String kind, String id) {
        return "https://open.spotify.com/" + kind + "/" + id;
    }

    /**
     * Every distinct Spotify link in pasted/shared text (many lines,
     * share-sheet prose, spotify: URIs), canonicalized, order kept.
     * spotify.link short links are kept as-is (they redirect; the
     * preview fetch follows the redirect to learn kind/id).
     */
    public static List<String> extractLinks(String text) {
        List<String> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        if (text == null) return out;
        Matcher m = ANY_URL.matcher(text);
        while (m.find()) {
            String raw = m.group().replaceAll("[)\\].,;]+$", "");
            String[] p = parseSpotify(raw);
            String url = p != null ? canonicalUrl(p[0], p[1])
                    : (raw.startsWith("http") ? raw : "https://" + raw);
            if (seen.add(url)) out.add(url);
        }
        return out;
    }

    /**
     * One safe folder name from any playlist title / user edit:
     * path separators and traversal can never escape the base folder.
     * Arabic and other Unicode letters are kept as-is.
     */
    public static String sanitizeFolderName(String name) {
        String s = name == null ? "" : name;
        s = s.replaceAll("[\\\\/:*?\"<>|\\u0000-\\u001f\\u007f]", " ");
        s = s.replaceAll("\\s+", " ").trim();
        s = s.replaceAll("^[. ]+", "").replaceAll("[. ]+$", "");
        if (s.length() > 80) {
            s = s.substring(0, 80).replaceAll("[. ]+$", "");
        }
        // Windows-reserved device names are also unwelcome on shared
        // storage viewed from a PC.
        String upper = s.toUpperCase(Locale.ROOT);
        if (upper.matches("CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]")) {
            s = s + " playlist";
        }
        return s.isEmpty() ? "Spotify playlist" : s;
    }

    /**
     * Make {@code wanted} unique against {@code taken} (case-insensitive,
     * like Android shared storage): "Mix", "Mix (2)", "Mix (3)"...
     * Returns the sanitized unique name; does not mutate {@code taken}.
     */
    public static String dedupeName(String wanted, Set<String> taken) {
        String base = sanitizeFolderName(wanted);
        Set<String> lower = new HashSet<>();
        if (taken != null) {
            for (String t : taken) {
                if (t != null) lower.add(t.toLowerCase(Locale.ROOT));
            }
        }
        if (!lower.contains(base.toLowerCase(Locale.ROOT))) return base;
        for (int i = 2; ; i++) {
            String cand = base + " (" + i + ")";
            if (!lower.contains(cand.toLowerCase(Locale.ROOT))) return cand;
        }
    }

    /** yt-dlp/ffmpeg temp files of a download still in flight. */
    public static boolean isTempFile(String name) {
        String n = name == null ? "" : name.toLowerCase(Locale.ROOT);
        return n.endsWith(".part") || n.endsWith(".ytdl")
                || n.endsWith(".temp") || n.contains(".part.");
    }

    /** Result of moving completed files between playlist folders. */
    public static final class MoveResult {
        public int moved = 0;
        public int skippedActive = 0;
        public int failed = 0;
    }

    /**
     * Move every completed file from {@code fromDir} to {@code toDir}
     * (created if needed), de-duplicating file names. Temp files of an
     * active download are left where they are -- the caller moves that
     * track into the new folder when it finishes. The old folder is
     * removed only when nothing is left in it.
     */
    public static MoveResult moveCompleted(File fromDir, File toDir) {
        MoveResult r = new MoveResult();
        if (fromDir == null || toDir == null
                || fromDir.equals(toDir) || !fromDir.isDirectory()) {
            return r;
        }
        if (!toDir.exists()) toDir.mkdirs();
        File[] files = fromDir.listFiles();
        if (files == null) return r;
        for (File f : files) {
            if (!f.isFile()) continue;
            if (isTempFile(f.getName())) {
                r.skippedActive++;
                continue;
            }
            File dest = uniqueFile(toDir, f.getName());
            if (f.renameTo(dest) || copyThenDelete(f, dest)) {
                r.moved++;
            } else {
                r.failed++;
            }
        }
        String[] left = fromDir.list();
        if (left != null && left.length == 0) fromDir.delete();
        return r;
    }

    /** First free file in {@code dir} for {@code name}: "a.mp3", "a (2).mp3". */
    public static File uniqueFile(File dir, String name) {
        File f = new File(dir, name);
        if (!f.exists()) return f;
        int dot = name.lastIndexOf('.');
        String stem = dot > 0 ? name.substring(0, dot) : name;
        String ext = dot > 0 ? name.substring(dot) : "";
        for (int i = 2; ; i++) {
            f = new File(dir, stem + " (" + i + ")" + ext);
            if (!f.exists()) return f;
        }
    }

    private static boolean copyThenDelete(File src, File dest) {
        try (java.io.InputStream in = new java.io.FileInputStream(src);
             java.io.OutputStream out = new java.io.FileOutputStream(dest)) {
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
        } catch (Exception e) {
            dest.delete();
            return false;
        }
        return src.delete();
    }
}
