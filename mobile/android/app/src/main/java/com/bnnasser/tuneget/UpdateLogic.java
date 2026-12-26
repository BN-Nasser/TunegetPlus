package com.bnnasser.tuneget;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Pure update logic (unit-tested): semver compare + asset picking. */
public final class UpdateLogic {
    private UpdateLogic() {}

    private static final Pattern VERSION =
            Pattern.compile("(\\d+)\\.(\\d+)(?:\\.(\\d+))?(?:-([0-9A-Za-z.-]+))?");

    /** Extract "1.8.0" / "1.8.0-beta.2" from a tag like "v1.8.0". */
    public static String versionFromTag(String tag) {
        if (tag == null) return "";
        Matcher m = VERSION.matcher(tag);
        if (!m.find()) return "";
        String v = m.group(1) + "." + m.group(2) + "."
                + (m.group(3) == null ? "0" : m.group(3));
        if (m.group(4) != null) v += "-" + m.group(4);
        return v;
    }

    /** Negative / zero / positive like Comparable. Release > prerelease. */
    public static int compareVersions(String a, String b) {
        String[] pa = split(a), pb = split(b);
        for (int i = 0; i < 3; i++) {
            int d = Integer.compare(num(pa[i]), num(pb[i]));
            if (d != 0) return d;
        }
        String preA = pa.length > 3 ? pa[3] : "";
        String preB = pb.length > 3 ? pb[3] : "";
        if (preA.isEmpty() && preB.isEmpty()) return 0;
        if (preA.isEmpty()) return 1;
        if (preB.isEmpty()) return -1;
        String[] xa = preA.split("\\."), xb = preB.split("\\.");
        for (int i = 0; i < Math.max(xa.length, xb.length); i++) {
            if (i >= xa.length) return -1;
            if (i >= xb.length) return 1;
            boolean na = xa[i].matches("\\d+"), nb = xb[i].matches("\\d+");
            int d = (na && nb)
                    ? Integer.compare(Integer.parseInt(xa[i]),
                                      Integer.parseInt(xb[i]))
                    : xa[i].compareTo(xb[i]);
            if (d != 0) return d;
        }
        return 0;
    }

    public static boolean isNewer(String latest, String current) {
        return !latest.isEmpty() && compareVersions(latest, current) > 0;
    }

    /** Index of the .apk asset name, or -1. */
    public static int pickApkIndex(String[] names) {
        if (names == null) return -1;
        for (int i = 0; i < names.length; i++) {
            if (names[i] != null
                    && names[i].toLowerCase().endsWith(".apk")) return i;
        }
        return -1;
    }

    /** Deep-link route for a tuneget:// URI, or "" when unknown. */
    public static String routeOf(String uri) {
        if (uri == null) return "";
        String u = uri.trim().toLowerCase();
        if (!u.startsWith("tuneget://")) return "";
        String rest = u.substring("tuneget://".length());
        int cut = rest.length();
        for (char c : new char[]{'/', '?', '#'}) {
            int i = rest.indexOf(c);
            if (i >= 0) cut = Math.min(cut, i);
        }
        String route = rest.substring(0, cut);
        switch (route) {
            case "update": case "paste": case "search":
            case "queue": case "download": case "library":
            case "settings": case "spotify":
                return route;
            default:
                return "";
        }
    }

    private static String[] split(String v) {
        String s = versionFromTag(v == null ? "" : v);
        if (s.isEmpty()) return new String[]{"0", "0", "0"};
        String core = s, pre = "";
        int dash = s.indexOf('-');
        if (dash >= 0) { core = s.substring(0, dash); pre = s.substring(dash + 1); }
        String[] n = core.split("\\.");
        return pre.isEmpty() ? n : new String[]{n[0], n[1], n[2], pre};
    }

    private static int num(String s) {
        try { return Integer.parseInt(s); } catch (Exception e) { return 0; }
    }
}
