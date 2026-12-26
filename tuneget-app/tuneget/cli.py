"""Tuneget terminal: spotDL-simple on the surface, full engine underneath.

    tg <url>                      smart picker on a terminal: video/audio,
                                  quality with sizes, format, folder, items
                                  (playlist), Enter approves. -y skips it.
    tg <url> --audio mp3 -y       audio only, no questions · --video 1080
    tuneget                       premium dashboard (TTY) / help (pipe)
    tg preview|search|library|queue|retry|paste|doctor|update|tui|get|ui …

The --json / --json-events engine contract is unchanged byte for byte;
Rich rendering only ever touches human output, and NO_COLOR / non-TTY
fall back to plain text with no ANSI codes.
"""
import argparse, json, os, re, sys, time, datetime, types
from . import APP_NAME, __version__, core, deps, term

COMMANDS = ["get", "audio", "playlist", "preview", "info", "search",
            "import", "history", "library", "queue", "retry", "paste",
            "subs", "selftest", "health", "doctor", "deps", "update",
            "media-refresh",
            "ui", "tui"]


def err(msg, hint=""):
    term.print_renderable(term.error_panel(msg, hint), stream=sys.stderr)


def print_menu(lang="en"):
    term.print_renderable(term.header(__version__, lang))
    term.print_renderable(term.help_panel(lang))


def parse_when(s):
    for f in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%H:%M"):
        try:
            d = datetime.datetime.strptime(s, f)
            if f == "%H:%M":
                n = datetime.datetime.now()
                d = n.replace(hour=d.hour, minute=d.minute, second=0, microsecond=0)
                if d <= n:
                    d += datetime.timedelta(days=1)
            return d.timestamp()
        except ValueError:
            pass
    raise SystemExit('Cannot read time "%s". Use "2026-12-01 03:00" or "03:00".' % s)


def apply_settings(a):
    core.SETTINGS["cookies_file"] = getattr(a, "cookies", None)
    core.SETTINGS["cookies_browser"] = getattr(a, "cookies_from_browser", None)
    if getattr(a, "no_chapters", False):
        core.SETTINGS["chapters"] = False
    if getattr(a, "no_embed", False):
        core.SETTINGS["embed"] = False
    if getattr(a, "again", False):
        core.SETTINGS["skip_known"] = False


def add_common(p):
    p.add_argument("--cookies", default=None, metavar="FILE",
                   help="cookies.txt, when YouTube says 'confirm you are not a bot'")
    p.add_argument("--cookies-from-browser", default=None, metavar="BROWSER",
                   help="chrome, firefox, edge, brave ...")
    p.add_argument("--lang", choices=["en", "ar"], default=argparse.SUPPRESS,
                   help="label language: en or ar (Arabic)")


def add_dl_opts(d):
    d.add_argument("-a", "--audio", action="store_true", help="audio only (default: video)")
    d.add_argument("-q", "--quality", default="best",
                   help="video: best/2160/1440/1080/720/480/360/240 (default best)")
    d.add_argument("-f", "--format", default="mp3", help="audio: mp3/m4a/opus/best (default mp3)")
    d.add_argument("-b", "--bitrate", default="192", help="mp3 kbps: 128/192/256/320 (default 192)")
    d.add_argument("-o", "--out", default=None, help="output folder (default ~/Downloads/Tuneget)")
    d.add_argument("-j", "--jobs", type=int, default=3, help="parallel downloads (default 3)")
    d.add_argument("--subs", default=None, metavar="LANGS", help="embed subtitles, e.g. en,ar")
    d.add_argument("--split-chapters", "--chapters", dest="chapters", action="store_true",
                   help="split into one file per chapter")
    d.add_argument("--no-chapters", action="store_true",
                   help="do not embed chapter markers (embedded by default)")
    d.add_argument("--no-embed", action="store_true",
                   help="do not embed thumbnail/metadata (embedded by default)")
    d.add_argument("--limit", type=int, default=None, metavar="KB/S", help="speed limit in KB/s")
    d.add_argument("--sponsorblock", choices=["remove", "mark"], default=None,
                   help="SponsorBlock: remove or mark sponsor segments")
    d.add_argument("--template", default=None, metavar="TMPL",
                   help="output filename template, e.g. '%%(uploader)s - %%(title)s'")
    d.add_argument("--preset", choices=sorted(term.PRESETS), default=None,
                   help="smart naming preset (instead of --template)")
    d.add_argument("--proxy", default=None, metavar="URL", help="proxy URL, e.g. socks5://127.0.0.1:1080")
    d.add_argument("--fragments", type=int, default=None, metavar="N", help="concurrent fragment downloads (1-16)")
    d.add_argument("--trim", default=None, metavar="START-END", help="download only a section, e.g. 01:30-04:00")
    d.add_argument("--again", action="store_true", help="download even if already in history")
    d.add_argument("--pick", action="store_true",
                   help="interactive picker (default on a terminal; -y skips it)")
    d.add_argument("--no-notify", action="store_true",
                   help="no desktop notification when finished")
    add_common(d)


def build_parser():
    ap = argparse.ArgumentParser(
        prog="tg",
        description="%s: download YouTube videos/playlists and Spotify playlists. "
                    "Simplest: tg <url>  ·  audio: tg audio <url>  ·  (tuneget also works)" % APP_NAME,
        epilog="Run 'tuneget' with no arguments for the dashboard (terminal) or help (pipe).")
    ap.add_argument("--version", action="version", version="%s %s" % (APP_NAME, __version__))
    ap.add_argument("--lang", choices=["en", "ar"], default=argparse.SUPPRESS,
                    help="label language: en or ar (Arabic)")
    sub = ap.add_subparsers(dest="cmd", metavar="command")
    d = sub.add_parser("get", help="download one or more links (video, playlist, Spotify)")
    d.add_argument("urls", nargs="+", metavar="URL")
    add_dl_opts(d)
    d.add_argument("--format-id", default=None, help="exact format id from 'tuneget info'")
    d.add_argument("--at", default=None, metavar="TIME",
                   help='start later: "2026-12-01 03:00" or "03:00". Keep this window open.')
    d.add_argument("-y", "--yes", action="store_true", help="skip the preview question")
    d.add_argument("--json-events", action="store_true",
                   help="emit one JSON object per line (engine contract for other apps)")
    au = sub.add_parser("audio", help="audio only: tg audio <url> [-f mp3]")
    au.add_argument("urls", nargs="+", metavar="URL"); add_dl_opts(au)
    au.add_argument("-y", "--yes", action="store_true")
    au.add_argument("--json-events", action="store_true")
    pl = sub.add_parser("playlist", help="download a whole playlist: tg playlist <url>")
    pl.add_argument("urls", nargs="+", metavar="URL"); add_dl_opts(pl)
    pl.add_argument("-y", "--yes", action="store_true")
    pl.add_argument("--json-events", action="store_true")
    pv = sub.add_parser("preview", help="look at links first: title, kind, item count, chapters")
    pv.add_argument("urls", nargs="+", metavar="URL")
    pv.add_argument("--json", action="store_true", help="raw JSON (engine contract)")
    add_common(pv)
    an = sub.add_parser("info", help="formats, chapters and subtitle languages")
    an.add_argument("url"); an.add_argument("--json", action="store_true", help="raw JSON")
    add_common(an)
    se = sub.add_parser("search", help="search YouTube and print links")
    se.add_argument("words", nargs="+"); se.add_argument("-n", type=int, default=10)
    se.add_argument("--json", action="store_true", help="raw JSON")
    se.add_argument("--pick", action="store_true", help="pick a result number to download")
    add_common(se)
    im = sub.add_parser("import", help="download every link in a text file")
    im.add_argument("file"); add_dl_opts(im)
    for name, help_ in (("history", "list downloaded items (or clear)"),
                        ("library", "your downloaded library (= history)")):
        h = sub.add_parser(name, help=help_)
        h.add_argument("--clear", action="store_true")
        h.add_argument("-n", type=int, default=30, help="how many to show")
        h.add_argument("--json", action="store_true", help="raw JSON")
        add_common(h)
    q = sub.add_parser("queue", help="unfinished queue saved from the last session")
    q.add_argument("--json", action="store_true", help="raw JSON"); add_common(q)
    rt = sub.add_parser("retry", help="re-download missing files and unfinished queue items")
    add_dl_opts(rt)
    pa = sub.add_parser("paste", help="download the YouTube/Spotify link on your clipboard")
    add_dl_opts(pa)
    pa.add_argument("-y", "--yes", action="store_true", help="skip the confirmation")
    s = sub.add_parser("subs", help="follow a channel or playlist and download new videos")
    ss = s.add_subparsers(dest="sub_cmd", metavar="action")
    sa = ss.add_parser("add", help="follow a link")
    sa.add_argument("url"); sa.add_argument("--every", type=int, default=60, metavar="MIN")
    sa.add_argument("-a", "--audio", action="store_true")
    sa.add_argument("-q", "--quality", default="best")
    sa.add_argument("-f", "--format", default="mp3"); add_common(sa)
    ss.add_parser("list", help="show what you follow")
    sr = ss.add_parser("remove", help="stop following"); sr.add_argument("id", type=int)
    sc = ss.add_parser("check", help="check now and download anything new")
    sc.add_argument("id", type=int, nargs="?"); add_common(sc)
    sw = ss.add_parser("watch", help="keep checking on schedule"); add_common(sw)
    sub.add_parser("selftest", help="real checks on this computer: PASS/FAIL with reasons")
    for name in ("health", "doctor"):
        hd = sub.add_parser(name, help="check ffmpeg, yt-dlp, node, spotdl, GPU encoders")
        hd.add_argument("--json", action="store_true", help="raw JSON"); add_common(hd)
    dp = sub.add_parser("deps", help="external dependencies: ffmpeg, yt-dlp, "
                        "spotdl, rich -- installed for your user, kept up to date")
    dp.add_argument("action", nargs="?", default="status",
                    choices=["status", "install", "update", "check",
                             "check-notify", "checker-install",
                             "checker-remove"])
    dp.add_argument("target", nargs="?", default=None,
                    choices=["ffmpeg", "ffprobe", "yt-dlp", "spotdl",
                             "rich", "all"],
                    help="install/update only this dependency")
    dp.add_argument("--yes", action="store_true",
                    help="consent to the download (for scripts)")
    dp.add_argument("--ffmpeg-path", default=None, metavar="PATH",
                    help="use an existing ffmpeg binary instead")
    dp.add_argument("--auto-update", dest="auto_update", action="store_true",
                    default=None, help="enable automatic dependency updates")
    dp.add_argument("--no-auto-update", dest="auto_update",
                    action="store_false",
                    help="disable automatic dependency updates")
    dp.add_argument("--json", action="store_true", help="raw JSON")
    dp.add_argument("--check-interval-hours", type=int, default=None,
                    choices=[1, 6, 12, 24, 72, 168, 0],
                    help="how often to check for dependency updates "
                         "(0 = off, default 24)")
    dp.add_argument("--notify", dest="notify_updates",
                    action="store_true", default=None,
                    help="desktop notification when updates are ready")
    dp.add_argument("--no-notify", dest="notify_updates",
                    action="store_false",
                    help="no desktop update notifications")
    dp.add_argument("--background", dest="background_checker",
                    action="store_true", default=None,
                    help="check even when Tuneget is closed "
                         "(system timer; not inside Snap)")
    dp.add_argument("--no-background", dest="background_checker",
                    action="store_false",
                    help="only check while Tuneget is open")
    dp.add_argument("--force", action="store_true",
                    help="with check-notify: check now, ignore interval")
    add_common(dp)
    up = sub.add_parser("update", help="update Tuneget itself from "
                        "GitHub Releases (check / download)")
    up.add_argument("action", nargs="?", default="check",
                    choices=["check", "download", "status"])
    up.add_argument("--force", action="store_true",
                    help="check now, ignore the interval")
    up.add_argument("--json", action="store_true", help="raw JSON")
    up.add_argument("-o", "--out", default=None,
                    help="download folder (default ~/Downloads/Tuneget/updates)")
    add_common(up)
    mr = sub.add_parser("media-refresh", help="ask Jellyfin or Plex to rescan")
    mr.add_argument("kind", choices=["jellyfin", "plex"])
    u = sub.add_parser("ui", help="open the Tuneget desktop window")
    u.add_argument("--port", type=int, default=8765); u.add_argument("--no-open", action="store_true")
    u.add_argument("--browser", action="store_true", help="open in the browser instead of the desktop window")
    u.add_argument("--tab", default=None, help="open on this tab")
    u.add_argument("--settings-tab", default=None,
                   help="open this Settings tab (e.g. dependencies)")
    u.add_argument("--update-deps", action="store_true",
                   help="start the dependency update on open")
    u.add_argument("--app-update", action="store_true",
                   help="open the in-app update screen (Settings > Updates)")
    tu = sub.add_parser("tui", help="premium terminal dashboard (keyboard driven)")
    add_common(tu)
    return ap


def build_bare_parser():
    """`tuneget <url> [--audio mp3|--video 1080] …` — the spotDL-simple form."""
    ap = argparse.ArgumentParser(
        prog="tg",
        description="Download a YouTube or Spotify link with friendly defaults.")
    ap.add_argument("urls", nargs="+", metavar="URL")
    ap.add_argument("--audio", nargs="?", const="mp3", default=None,
                    metavar="FORMAT", help="audio only: mp3 (default), m4a, opus")
    ap.add_argument("--video", nargs="?", const="best", default=None,
                    metavar="QUALITY", help="video quality: best (default), 1080, 720 …")
    ap.add_argument("-q", "--quality", default=None)
    ap.add_argument("-f", "--format", default=None)
    ap.add_argument("-b", "--bitrate", default="192")
    ap.add_argument("-o", "--out", default=None, help="output folder")
    ap.add_argument("-j", "--jobs", type=int, default=3)
    ap.add_argument("--subs", default=None, metavar="LANGS")
    ap.add_argument("--chapters", action="store_true", help="split into one file per chapter")
    ap.add_argument("--no-chapters", action="store_true")
    ap.add_argument("--no-embed", action="store_true")
    ap.add_argument("--limit", type=int, default=None, metavar="KB/S")
    ap.add_argument("--at", default=None, metavar="TIME", help="schedule, e.g. 03:00")
    ap.add_argument("--preset", choices=sorted(term.PRESETS), default=None)
    ap.add_argument("--template", default=None)
    ap.add_argument("--sponsorblock", choices=["remove", "mark"], default=None)
    ap.add_argument("--proxy", default=None)
    ap.add_argument("--fragments", type=int, default=None)
    ap.add_argument("--trim", default=None)
    ap.add_argument("--again", action="store_true")
    ap.add_argument("--pick", action="store_true",
                    help="interactive picker (default on a terminal; -y skips)")
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("-y", "--yes", action="store_true")
    ap.add_argument("--json-events", action="store_true")
    add_common(ap)
    return ap


def looks_like_url(arg):
    a = arg or ""
    return ("://" in a or a.startswith(("www.", "open.spotify.com/",
                                       "youtube.com/", "youtu.be/"))
            or bool(re.fullmatch(r"[A-Za-z0-9_-]{11}", a)))


# ------------------------------------------------------------------ commands
def cmd_preview(urls, lang="en"):
    items = core.preview(urls)
    term.print_renderable(term.preview_table(items, lang))
    for x in items:
        for ch in (x.get("chapters") or [])[:8]:
            print("    %s  %s" % (term.fmt_t(ch["start"]), ch["title"]))
        if x.get("error"):
            err("%s — %s" % (x["url"], x["error"]), term.hint_for(x["error"]))
    return items


def _history_file(store, url):
    try:
        row = store.q("SELECT file,title FROM history WHERE url=?", (url,), one=True)
        return row or {}
    except Exception:
        return {}


def run_downloads(m, urls, mode, a, opts, lang="en", store=None):
    je = getattr(a, "json_events", False)

    def emit(obj):                                   # engine contract: unchanged
        if je:
            print(json.dumps(obj, ensure_ascii=False), flush=True)

    r = m.add(urls, mode, a.quality, a.format, a.bitrate, a.out, **opts)
    emit({"event": "queued", "added": r["added"], "errors": r["errors"],
          "skipped": r.get("skipped", [])})
    if not je:
        for u in r.get("skipped", []):
            row = _history_file(store, u) if store else {}
            where = (" → %s" % row["file"]) if row.get("file") else ""
            print("↷ %s: %s%s  (%s)" % (term.t(lang, "already"),
                                        row.get("title") or u, where,
                                        term.t(lang, "again_hint")))
        for e in r["errors"]:
            err("%s — %s" % (e["url"], e["error"]), term.hint_for(e["error"]))
    if not r["added"]:
        # everything already in the library is success, not failure
        return 0 if r.get("skipped") and not r["errors"] else 1
    if not je:
        print("✓ %d item(s) queued · %s · %s" % (
            len(r["added"]), term.t(lang, "embed_on"),
            term.t(lang, "chapters_on")))
    tty = sys.stdout.isatty()
    seen, t0, s = {}, time.time(), []
    progress = None if je else term.DownloadProgress(lang)
    try:
        if progress:
            progress.__enter__()
        while True:
            s = m.snapshot()
            busy = [x for x in s if x["state"] not in ("done", "error", "cancelled")]
            if je and not tty:
                done = sum(x["state"] == "done" for x in s)
                for x in s:
                    key = (x["state"], int(x["pct"] // 5))
                    if seen.get(x["id"]) != key and x["state"] in (
                            "downloading", "processing", "done", "error", "cancelled"):
                        seen[x["id"]] = key
                        emit({"event": "job", **x})
            elif progress:
                progress.update(s)
            if not busy:
                break
            time.sleep(0.4)
    except KeyboardInterrupt:
        m.cancel()
        print("\nStopped. Unfinished items were cancelled — `tg retry` resumes them.")
        return 130
    finally:
        if progress:
            progress.__exit__()
    ok = 0
    for x in s:
        if x["state"] == "done":
            ok += 1
            if not je:
                print(" ✓ %s  → %s" % (x["title"], x["file"]))
                if x.get("warning"):
                    print("   ⚠ %s" % x["warning"])
        elif not je:
            e = x["error"] or x["state"]
            err("%s: %s" % (x["title"], e[:160]), term.hint_for(e))
    emit({"event": "finished", "jobs": s})
    total = sum(x["size"] or 0 for x in s if x["state"] == "done")
    if not je:
        print("%d/%d %s%s" % (ok, len(s), term.t(lang, "finished"),
              ("  ·  %s  ·  %s  ·  %s: %s" % (
                  term.fmt_b(total), term.fmt_t(time.time() - t0),
                  term.t(lang, "folder"), a.out or core.default_dir())) if ok else ""))
        if ok and not getattr(a, "no_notify", False):
            term.notify("Tuneget", "%d/%d %s" % (ok, len(s), term.t(lang, "finished")))
    return 0 if ok == len(s) else 2


def dl_opts_from(a):
    opts = {}
    if getattr(a, "subs", None):
        opts["subs"] = a.subs.split(",") if isinstance(a.subs, str) else a.subs
    if getattr(a, "chapters", False):
        opts["split_chapters"] = True
    if getattr(a, "limit", None):
        opts["ratelimit_kbps"] = a.limit
    if getattr(a, "format_id", None):
        opts["format_id"] = a.format_id
    if getattr(a, "again", False):
        opts["force"] = True
    if getattr(a, "at", None):
        opts["run_at"] = parse_when(a.at) if isinstance(a.at, str) else a.at
    if getattr(a, "sponsorblock", None):
        opts["sponsorblock"] = a.sponsorblock
    template = getattr(a, "template", None) or term.preset_template(
        getattr(a, "preset", None))
    if template:
        opts["filename_template"] = template
    if getattr(a, "proxy", None):
        opts["proxy"] = a.proxy
    if getattr(a, "fragments", None):
        opts["concurrent_fragments"] = a.fragments
    if getattr(a, "trim", None):
        opts["trim"] = a.trim
    if getattr(a, "container", None):
        opts["container"] = a.container
    return opts


def _deps_offer_text(st):
    ff = st.get("ffmpeg") or {}
    offer = ff.get("install_offer") or {}
    size = round((offer.get("size") or 0) / 1e6)
    snap = ("  Snap note: the Snap sandbox cannot run your system "
            "ffmpeg/yt-dlp, so Tuneget installs its own verified copies "
            "in the Snap user data folder (outside Snap, existing "
            "copies are reused).\n" if ff.get("snap") else
            "  Existing current copies on this computer are reused, "
            "never downloaded again.\n")
    return ("ffmpeg is not installed. Tuneget does not bundle it (to stay "
            "small); it can install a verified copy for your user only -- "
            "no admin/sudo, one time, then kept up to date "
            "automatically.\n"
            "  ffmpeg: ~%d MB download from %s (SHA-256 checked; ~%d MB "
            "installed, ffmpeg only -- ffprobe is optional and not "
            "installed)\n"
            "  Installs to: %s\n"
            "  yt-dlp (~3 MB) and rich (~2 MB) from PyPI are installed "
            "for your user too; spotdl is asked separately on first "
            "Spotify use.\n"
            "%s"
            "Without ffmpeg, downloads still work with a pre-merged "
            "format / original audio." % (size, offer.get("source", ""),
                                          round((offer.get(
                                              "installed_size") or 0) / 1e6),
                                          offer.get("dest", st.get("root")),
                                          snap))


def _refresh_ffmpeg():
    fn = getattr(core, "refresh_ffmpeg", None)
    if fn:
        fn(force=True)
    return getattr(core, "HAS_FFMPEG", True)


def ensure_ffmpeg_consent(a):
    """First-need consent prompt (terminal only). Never downloads silently;
    -y/--json-events/pipes do not count as consent."""
    if _refresh_ffmpeg():
        return True
    st = deps.status()
    if not st["needs_consent"]:
        if not getattr(a, "json_events", False):
            print("Note: ffmpeg not found -- using pre-merged/original "
                  "audio fallback. `tg deps install` fixes it.")
        return False
    if not (sys.stdin.isatty() and sys.stdout.isatty()) or \
            getattr(a, "json_events", False):
        print("Note: ffmpeg not found -- using fallback. "
              "Run `tg deps install` to install it for your user.")
        return False
    print("\n" + _deps_offer_text(st))
    try:
        choice = input("[I]nstall now / [U]se existing ffmpeg path / "
                       "[L]ater (fallback): ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        choice = "l"
    if choice in ("i", "install", "y", "yes"):
        try:
            print("Installing dependencies…")
            deps.install_all()
            _refresh_ffmpeg()
            print("✓ ffmpeg ready: %s" % getattr(core, "FFMPEG_PATH", ""))
            return getattr(core, "HAS_FFMPEG", False)
        except Exception as e:
            err("Dependency install failed: %s" % e,
                "Downloads continue with the fallback. Retry: "
                "`tg deps install`")
            return False
    if choice in ("u", "use"):
        try:
            path = input("Path to your ffmpeg binary: ").strip()
            deps.set_custom_ffmpeg(path)
            _refresh_ffmpeg()
            print("✓ Using ffmpeg: %s" % getattr(core, "FFMPEG_PATH", ""))
            return getattr(core, "HAS_FFMPEG", False)
        except Exception as e:
            err(str(e), "Downloads continue with the fallback.")
            return False
    deps.decline()
    print("OK -- fallback stays on. Install any time: `tg deps install`")
    return False


def _consent_prompt(a, title, body, install, decline_what):
    """Terminal first-use consent. -y/--json-events/pipes are NOT
    consent: in those modes nothing is downloaded, ever."""
    if getattr(a, "json_events", False) or not (
            sys.stdin.isatty() and sys.stdout.isatty()):
        print("Note: %s Run `tg deps install %s` to install it for "
              "your user." % (title, decline_what))
        return False
    print("\n" + body)
    try:
        choice = input("[I]nstall now / [L]ater: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        choice = "l"
    if choice in ("i", "install", "y", "yes"):
        try:
            print("Installing…")
            install()
            return True
        except Exception as e:
            err("Install failed: %s" % e,
                "Retry: `tg deps install %s`" % decline_what)
            return False
    deps.decline(decline_what)
    print("OK -- remembered, no nagging. Install any time: "
          "`tg deps install %s`" % decline_what)
    return False


def ensure_download_deps(a, urls):
    """First-use consent for yt-dlp (YouTube) / spotdl (Spotify).
    Existing working copies are reused silently -- no prompt, no
    download. Returns False when a needed dep is missing/refused."""
    from . import spotify
    st = deps.status()
    ok = True
    if any(spotify.is_spotify(u) for u in urls) and \
            not st["spotdl"]["found"]:
        if st["spotdl"]["declined"]:
            err("Spotify needs spotdl (not installed).",
                "Install it for your user: `tg deps install spotdl`")
            return False
        offer = st["spotdl"]["install_offer"] or {}
        py_note = ("\n  Python %s will also be downloaded from "
                   "python.org (no Python found on this computer)."
                   % round((offer.get("python_offer") or {}).get(
                       "size", 0) / 1e6)
                   if offer.get("python_offer") else "")
        ok = _consent_prompt(
            a, "spotdl is not installed.",
            "Spotify needs spotdl. Tuneget does not bundle it (to stay "
            "small); it can install a verified copy for your user "
            "only -- no admin/sudo.\n"
            "  Download: ~%d MB from PyPI (every wheel SHA-256 "
            "checked; ~%d MB installed)\n  Installs to: %s%s\n"
            "YouTube/local features keep working without it."
            % (round((offer.get("size") or 0) / 1e6),
               round((offer.get("installed_size") or 0) / 1e6),
               offer.get("dest"), py_note),
            lambda: deps.install_spotdl(), "spotdl") and ok
    if any(not spotify.is_spotify(u) for u in urls) and \
            not st["yt_dlp"]["found"]:
        if st["declined"]:
            err("YouTube needs yt-dlp (not installed).",
                "Install it for your user: `tg deps install`")
            return False
        ok = _consent_prompt(
            a, "yt-dlp is not installed.",
            "YouTube needs yt-dlp. Tuneget does not bundle it (to stay "
            "small); it can install a verified copy for your user "
            "only -- no admin/sudo.\n"
            "  Download: ~3 MB from PyPI (SHA-256 checked)\n"
            "  Installs to: %s" % st["root"],
            lambda: deps.install_yt_dlp(), "ffmpeg") and ok
    return ok


def ensure_rich(a=None):
    """Terminal dashboard needs rich (external). Offer once, else plain."""
    if term.HAVE_RICH:
        return True
    if deps.activate_rich():
        return True
    st = deps.load_state()
    if st.get("rich_declined_at"):
        return False
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    print("\nThe premium terminal dashboard needs rich. Tuneget does "
          "not bundle it (to stay small); install a verified copy for "
          "your user (~2 MB from PyPI, no admin)?")
    try:
        choice = input("[I]nstall now / [L]ater (plain text): ") \
            .strip().lower()
    except (EOFError, KeyboardInterrupt):
        choice = "l"
    if choice not in ("i", "install", "y", "yes"):
        deps.decline("rich")
        return False
    try:
        deps.install_rich()
    except Exception as e:
        err("rich install failed: %s" % e, "Plain text mode stays on.")
        return False
    print("✓ rich installed -- restart `tg` for the dashboard.")
    return False  # term already imported without rich this process


def cmd_update(a, lang="en"):
    """tg update [check|download|status] -- Tuneget itself, not deps."""
    from . import update as app_update
    action = getattr(a, "action", "check") or "check"
    if action == "status":
        st = app_update.status()
        if getattr(a, "json", False):
            print(json.dumps(st, ensure_ascii=False, indent=1,
                             default=str))
            return 0
        s = st["settings"]
        print("Tuneget %s (%s)" % (__version__, st["platform"]))
        print("  auto-check: %s · every %s h · notify: %s · last check: %s"
              % ("on" if s["auto_check"] else "off",
                 s["check_interval_hours"],
                 "on" if s["notify"] else "off",
                 time.strftime("%Y-%m-%d %H:%M",
                               time.localtime(s["last_check"]))
                 if s["last_check"] else "never"))
        c = st["result"]
        if c and c.get("available"):
            print("  update available: %s -- `tg update download`"
                  % c["latest"])
        return 0
    r = app_update.check(force=True)
    if action == "check":
        if getattr(a, "json", False):
            print(json.dumps(r, ensure_ascii=False, indent=1,
                             default=str))
            return 0
        if not r.get("ok"):
            print("Could not check for updates (%s). You have Tuneget %s."
                  % (r.get("error") or "offline", __version__))
            return 1
        if r.get("available"):
            size = (" (%.1f MB)" % (r["size"] / 1e6)) if r.get("size") else ""
            print("Tuneget %s is available%s -- you have %s."
                  % (r["latest"], size, __version__))
            if r.get("notes"):
                print(r["notes"][:600])
            if r.get("platform") == "snap":
                print("Snap updates itself; right now: "
                      "sudo snap refresh tuneget")
            else:
                print("Download it inside the app (Settings > Updates) "
                      "or: tg update download")
        elif r.get("newer_without_asset"):
            print("Tuneget %s exists but has no download for this "
                  "platform yet. See %s"
                  % (r["latest"], r.get("release_url") or ""))
        else:
            print("Tuneget %s is up to date." % __version__)
        return 0
    # download
    if not r.get("available"):
        print("No newer version to download (you have %s)." % __version__)
        return 0
    if not r.get("assets"):
        print("Snap updates itself; right now: sudo snap refresh tuneget")
        return 0
    dest = getattr(a, "out", None) or os.path.join(
        core.default_dir(), "updates")
    print("Downloading Tuneget %s to %s ..." % (r["latest"], dest))
    try:
        st = app_update.download_sync(dest, result=r)
    except Exception as e:
        err("Update download failed: %s" % e)
        return 1
    for f in st["files"]:
        print("  " + f)
    print(app_update.install_guidance()["body"])
    return 0


def cmd_deps(a, lang="en"):
    if getattr(a, "ffmpeg_path", None):
        r = deps.set_custom_ffmpeg(a.ffmpeg_path)
        _refresh_ffmpeg()
        print("✓ Using existing ffmpeg %s at %s" % (r["version"], r["path"]))
        return 0
    if isinstance(getattr(a, "auto_update", None), bool) or \
            isinstance(getattr(a, "check_interval_hours", None), int) or \
            isinstance(getattr(a, "notify_updates", None), bool) or \
            isinstance(getattr(a, "background_checker", None), bool):
        deps.set_update_settings(
            auto_update=a.auto_update if isinstance(
                getattr(a, "auto_update", None), bool) else None,
            check_interval_hours_value=a.check_interval_hours
            if isinstance(getattr(a, "check_interval_hours", None),
                          int) else None,
            notify_updates=a.notify_updates if isinstance(
                getattr(a, "notify_updates", None), bool) else None,
            background_checker=a.background_checker if isinstance(
                getattr(a, "background_checker", None), bool) else None)
        from . import updater
        if getattr(a, "background_checker", None) is False:
            updater.remove_background_checker()
        elif getattr(a, "background_checker", None) or \
                getattr(a, "check_interval_hours", None) is not None:
            if deps.load_state().get("background_checker") is not False:
                print("  " + updater.install_background_checker(
                    getattr(a, "check_interval_hours", None))["detail"])
        print("✓ Update settings saved (auto-update %s, check every "
              "%s h, notifications %s, background %s)."
              % ("on" if deps.load_state().get("auto_update")
                 is not False else "off",
                 deps.check_interval_hours(),
                 "on" if deps.load_state().get("notify_updates")
                 is not False else "off",
                 "on" if deps.load_state().get("background_checker")
                 is not False else "off"))
    action = getattr(a, "action", "status") or "status"
    if action in ("check-notify", "checker-install", "checker-remove"):
        from . import updater
        if action == "checker-install":
            print(updater.install_background_checker()["detail"])
            return 0
        if action == "checker-remove":
            print(updater.remove_background_checker()["detail"])
            return 0
        app_r = updater.check_app_and_notify(
            force=getattr(a, "force", False))
        r = updater.check_and_notify(force=getattr(a, "force", False))
        r["app_update"] = {k: app_r.get(k) for k in
                           ("current", "latest", "available", "ok")}
        if getattr(a, "json", False):
            print(json.dumps(r, ensure_ascii=False, indent=1,
                             default=str))
        elif r.get("skipped"):
            print("Dependency check skipped (%s)." % r["skipped"])
        elif r.get("updated"):
            print("Updated: %s" % ", ".join(r["updated"]))
        elif r.get("available"):
            print("Update available: %s — `tg deps update`"
                  % ", ".join(r["available"]))
        else:
            print("Dependencies are up to date.")
        return 0
    if action == "status":
        st = deps.status()
        if getattr(a, "json", False):
            print(json.dumps(st, ensure_ascii=False, indent=1))
            return 0 if st["ffmpeg"]["found"] and st["yt_dlp"]["found"] else 1
        ff, yd = st["ffmpeg"], st["yt_dlp"]
        print("Dependencies (installed for your user, not in the package)")
        print("  folder: %s" % st["root"])
        if ff["found"]:
            print("  ✓ ffmpeg %s (%s) %s"
                  % (ff["version"], ff["source"], ff["path"]))
        else:
            print("  ✗ ffmpeg missing")
            print("    " + _deps_offer_text(st).replace("\n", "\n    "))
            print("    or system package: %s" % ff["system_hint"])
        if yd.get("found"):
            print("  ✓ yt-dlp %s (%s)"
                  % (yd.get("effective_version"),
                     {"managed": "user-managed, auto-updated",
                      "system": "your existing system copy — reused, "
                                "never re-downloaded"}.get(
                          yd.get("effective_source"), yd.get(
                              "effective_source"))))
        else:
            print("  ✗ yt-dlp missing (not bundled) — "
                  "`tg deps install` adds it (~3 MB from PyPI)")
        if ff.get("ffprobe"):
            print("  ✓ ffprobe (optional) %s" % ff["ffprobe"])
            if ff.get("ffprobe_managed"):
                print("    managed copy, ~%d MB — `tg deps install "
                      "ffprobe` is not needed; remove it any time in "
                      "Settings > Dependencies to free the space"
                      % round((ff.get("ffprobe_size") or 0) / 1e6))
        else:
            print("  ○ ffprobe not installed (optional — no feature "
                  "needs it; `tg deps install ffprobe` adds it)")
        if ff.get("pending_version"):
            print("  … ffmpeg %s downloaded in the background; "
                  "activates when idle / next start"
                  % ff["pending_version"])
        ist = st.get("install_state") or {}
        if ist.get("state") in ("checking", "downloading",
                                "installing", "ready"):
            print("  … %s %s%%" % (ist.get("message") or ist["state"],
                                   ist.get("pct") or 0))
        elif ist.get("state") == "error":
            print("  ! last background update failed: %s "
                  "(current copies still work)" % ist.get("error"))
        sp, rc = st["spotdl"], st["rich"]
        if sp["found"]:
            print("  ✓ spotdl %s (%s) %s"
                  % (sp["version"],
                     {"managed": "user-managed, auto-updated",
                      "system": "your existing copy — reused, never "
                                "re-downloaded",
                      "custom": "your chosen path",
                      "env": "TUNEGET_SPOTDL"}.get(sp["source"],
                                                   sp["source"]),
                     sp["path"] or ""))
        else:
            print("  ✗ spotdl missing (not bundled; Spotify only) — "
                  "`tg deps install spotdl` (~42 MB from PyPI)")
        if rc["found"]:
            print("  ✓ rich %s (%s)"
                  % (rc["version"],
                     "user-managed, auto-updated"
                     if rc["source"] == "managed"
                     else "your existing copy — reused"))
        else:
            print("  ○ rich missing (not bundled; terminal dashboard "
                  "only, CLI stays plain) — `tg deps install rich`")
        if st.get("python"):
            print("  ✓ python %s (%s) %s"
                  % (st["python"]["version"], st["python"]["source"],
                     st["python"]["path"]))
        from . import updater
        print("  checker: %s" % updater.checker_status()["detail"])
        print("  auto-update: %s · check every %s h · notify: %s · "
              "last check: %s"
              % ("on" if st["auto_update"] else "off",
                 st["check_interval_hours"],
                 "on" if st["notify_updates"] else "off",
                 time.strftime("%Y-%m-%d %H:%M",
                               time.localtime(st["last_check"]))
                 if st["last_check"] else "never"))
        return 0 if ff["found"] and yd.get("found") else 1
    if action == "check":
        r = deps.check_updates()
        if getattr(a, "json", False):
            print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
        else:
            for name in ("ffmpeg", "yt_dlp", "spotdl", "rich"):
                x = r.get(name) or {}
                installed = x.get("installed") or x.get("current_version")
                if x.get("error"):
                    msg = x["error"]
                elif not installed:
                    msg = "not installed — `tg deps install%s`" % (
                        "" if name in ("ffmpeg", "yt_dlp")
                        else " " + name)
                elif x.get("update_available"):
                    msg = "update available (%s)" % x.get("reason", "")
                else:
                    msg = "up to date — existing copy reused"
                print("  %s: %s" % (name, msg))
        return 0
    # install / update need explicit consent on a terminal
    st = deps.status()
    if action == "install" and not st["ffmpeg"]["found"] and \
            getattr(a, "target", None) in (None, "all", "ffmpeg"):
        print(_deps_offer_text(st))
    if action == "install" and getattr(a, "target", None) == "spotdl" \
            and not st["spotdl"]["found"]:
        offer = st["spotdl"]["install_offer"] or {}
        print("spotdl is not bundled. Verified download ~%d MB from "
              "PyPI (~%d MB installed) into %s, for your user only."
              % (round((offer.get("size") or 0) / 1e6),
                 round((offer.get("installed_size") or 0) / 1e6),
                 offer.get("dest")))
    if not getattr(a, "yes", False):
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            err("This downloads dependencies for your user. "
                "Re-run with --yes to consent in scripts.")
            return 1
        try:
            if input("Proceed? [y/N] ").strip().lower() not in ("y", "yes"):
                print("Cancelled -- nothing downloaded.")
                return 0
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled -- nothing downloaded.")
            return 0
    target = getattr(a, "target", None)
    try:
        if action == "install" and target == "spotdl":
            r = deps.install_spotdl()
            print("✓ spotdl %s ready (%s)"
                  % (r.get("version"),
                     r.get("skipped") or "user-managed"))
            return 0
        if action == "install" and target == "rich":
            r = deps.install_rich()
            print("✓ rich %s ready (%s)"
                  % (r.get("version"),
                     r.get("skipped") or "user-managed"))
            return 0
        if action == "install" and target == "yt-dlp":
            r = deps.install_yt_dlp()
            print("✓ yt-dlp %s ready" % r.get("version"))
            return 0
        if action == "install" and target == "ffmpeg":
            deps.install_ffmpeg()
            _refresh_ffmpeg()
            print("✓ ffmpeg ready: %s" % core.FFMPEG_PATH)
            return 0
        if action == "install" and target == "ffprobe":
            r = deps.install_ffprobe()
            _refresh_ffmpeg()
            print("✓ ffprobe ready: %s%s" % (
                r.get("path"),
                " (existing copy reused)" if r.get("skipped") else ""))
            return 0
        if action == "install":
            deps.install_all(include_spotdl=(target == "all"))
        else:
            r = deps.update_all()
            if r.get("skipped") == "already-running":
                print("A dependency update is already running in the "
                      "background.")
        _refresh_ffmpeg()
    except Exception as e:
        err("Dependency %s failed: %s" % (action, e),
            "Your previous copies still work. Retry: `tg deps %s`"
            % action)
        return 1
    print("✓ Dependencies ready. ffmpeg: %s"
          % (getattr(core, "FFMPEG_PATH", None) or "—"))
    return 0


def start_download(a, urls, mode, lang, pick_default=True):
    """Shared tail. On a terminal the smart picker is the default:
    choose video/audio, quality+size, format, folder and items, then
    Enter approves. `-y`, --json-events or a pipe skip it (scripts/Rukn)."""
    apply_settings(a)
    if not ensure_download_deps(a, urls):
        return 1
    opts = dl_opts_from(a)
    want_pick = (getattr(a, "pick", False) or pick_default) \
        and term.HAVE_RICH \
        and not getattr(a, "yes", False) \
        and not getattr(a, "json_events", False)
    if want_pick and sys.stdin.isatty() and sys.stdout.isatty():
        a._mode_hint = mode
        picked = cmd_pick(urls, a, lang)
        if picked is None:
            print("Cancelled.")
            return 0
        urls, mode, opts = picked
    ensure_ffmpeg_consent(a)
    store = core.Store()
    m = core.Manager(getattr(a, "jobs", 3), store=store)
    return run_downloads(m, urls, mode, a, opts, lang, store=store)


def cmd_pick(urls, a, lang):
    """Smart picker: type, quality with sizes, format, folder, items, approve."""
    from . import tui
    print("Looking at the link…", flush=True)
    items = None
    if len(urls) == 1:
        try:
            r = core.analyze(urls[0])       # formats+sizes for a single video
            items = [{"url": urls[0], "kind": r.get("kind"),
                      "title": r.get("title"), "count": r.get("count", 1),
                      "duration": r.get("duration"),
                      "uploader": r.get("uploader"),
                      "formats": r.get("formats") or [],
                      "items": r.get("entries") or []}]
            if r.get("kind") == "video":
                items[0]["items"] = [{"title": r.get("title"),
                                      "url": r.get("url") or urls[0],
                                      "duration": r.get("duration")}]
        except Exception:
            items = None
    if items is None:
        items = core.preview(urls)
    st = tui.State(lang=lang, screen="picker")
    st.items = tui._picker_rows(items)
    st.urls = urls
    tui._picker_meta(st, items)
    st.folder = getattr(a, "out", None) or core.default_dir()
    st.selected = set(range(len(st.items)))
    st.explicit_selection = True
    st.mode = getattr(a, "_mode_hint", "video") or "video"
    # preselect whatever the user already typed on the command line
    q = str(getattr(a, "quality", "best") or "best")
    for i, (qv, _label, _size) in enumerate(st.quality_options()):
        if qv == q:
            st.quality_index = i
            break
    if getattr(a, "format", None) in tui.AUDIO_FORMATS:
        st.audio_index = tui.AUDIO_FORMATS.index(a.format)
    if str(getattr(a, "bitrate", "192")) in tui.BITRATES:
        st.bitrate_index = tui.BITRATES.index(str(a.bitrate))
    if not st.items:
        err("Nothing pickable in that link.", term.hint_for("unavailable"))
        return None
    con = term.make_console()
    while True:
        con.clear()
        con.print(tui.picker_panel(st))
        action = tui.handle_key(st, tui._read_key())
        if action == "cancel-picker" or st.screen == "dashboard":
            return None
        if action == "range-prompt":
            raw = input("Select items (all, none, 1-5,8,10-12): ")
            sel = tui.parse_selection(raw, len(st.items))
            if sel is None:
                st.message = "Could not read %r — try 1-5,8 or all." % raw.strip()
            else:
                st.selected, st.message = sel, ""
        elif action == "folder-prompt":
            raw = input("Output folder [%s]: " % st.folder)
            if raw.strip():
                st.folder = os.path.expanduser(raw.strip())
        elif action == "confirm-download":
            break
    o = st.download_opts()
    a.quality, a.format, a.bitrate = o["quality"], o["format"], o["bitrate"]
    a.out = o["folder"] or a.out
    a.container = o["container"]
    a.subs, a.limit, a.at = o["subs"], o["limit"], o["at"]
    if not o["chapters"]:
        core.SETTINGS["chapters"] = False
    if not o["embed"]:
        core.SETTINGS["embed"] = False
    chosen = st.chosen_urls()
    print("✓ Approved: %d item(s) · %s · %s · %s" % (
        len(chosen), o["mode"],
        o["quality"] + "p" if o["mode"] == "video" and o["quality"] != "best"
        else (o["quality"] if o["mode"] == "video" else o["format"]),
        a.out))
    return chosen, o["mode"], dl_opts_from(a)


def tui_engine(lang):
    """Adapter the dashboard drives; download reuses the real Manager."""
    eng = types.SimpleNamespace(version=__version__, settings=core.SETTINGS)
    store = core.Store()
    try:
        eng.data_folder = os.path.dirname(
            store.db.execute("PRAGMA database_list").fetchone()[2])
    except Exception:
        eng.data_folder = ""

    def download(urls, opts, progress=None):
        if not opts.get("chapters", True):
            core.SETTINGS["chapters"] = False
        if not opts.get("embed", True):
            core.SETTINGS["embed"] = False
        a = types.SimpleNamespace(
            quality=opts.get("quality", "best"), format=opts.get("format", "mp3"),
            bitrate=opts.get("bitrate", "192"), out=opts.get("folder"),
            container=opts.get("container"), subs=opts.get("subs"),
            limit=opts.get("limit"), at=opts.get("at"), chapters=False,
            again=False, sponsorblock=None, template=None, preset=None,
            proxy=None, fragments=None, trim=None, format_id=None,
            json_events=False, no_notify=False)
        m = core.Manager(3, store=store)
        r = m.add(urls, opts.get("mode", "video"), a.quality, a.format,
                  a.bitrate, a.out, **dl_opts_from(a))
        while True:
            snap = m.snapshot()
            if progress:
                progress(snap)
            if not [x for x in snap if x["state"] not in
                    ("done", "error", "cancelled")]:
                break
            time.sleep(0.4)
        done = sum(x["state"] == "done" for x in snap)
        if done:
            term.notify("Tuneget", "%d/%d %s" % (done, len(snap),
                                                 term.t(lang, "finished")))
        return snap

    def retry():
        urls = retry_urls(store)
        if not urls:
            return []
        return download(urls, {"mode": "video"})

    eng.preview = core.preview
    eng.default_dir = core.default_dir
    eng.search = core.search_youtube
    eng.history = lambda n=30: store.history(n)
    eng.diagnostics = core.diagnostics
    eng.split_links = core.split_links
    eng.clipboard_urls = lambda: term.extract_urls(term.read_clipboard())
    eng.download = download
    eng.retry = retry
    eng.queue = store.load_queue
    return eng


def retry_urls(store):
    """Missing library files + unfinished saved queue, de-duplicated."""
    urls = []
    for row in store.history(500):
        if row.get("file") and not os.path.exists(row["file"]) and row.get("url"):
            urls.append(row["url"])
    for spec in store.load_queue():
        if spec.get("url") and spec["url"] != "spotdl":
            urls.append(spec["url"])
    seen, out = set(), []
    for u in urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    # Icon-launch guard: the Snap app command already ends in "ui"
    # (bin/tuneget ui) and snapd keeps desktop-file Exec arguments, so
    # an "Exec=tuneget ui" desktop file delivered "ui ui" and argparse
    # exited silently -- clicking the icon did nothing. Collapse a
    # duplicated leading "ui" so any such launcher still opens.
    while argv[:2] == ["ui", "ui"]:
        argv = argv[1:]
    lang = term.lang_of()
    # `tuneget` / `tuneget --lang ar`: dashboard on a TTY, help on a pipe.
    bare_lang = [x for x in argv if x not in ("--lang", "en", "ar")
                 and not x.startswith("--lang=")]
    if not bare_lang:
        for i, x in enumerate(argv):
            if x == "--lang" and i + 1 < len(argv):
                lang = term.lang_of(argv[i + 1])
            elif x.startswith("--lang="):
                lang = term.lang_of(x.split("=", 1)[1])
        if sys.stdin.isatty() and sys.stdout.isatty():
            if not ensure_rich():
                print_menu(lang)
                return 0
            from . import tui
            return tui.run_tui(tui_engine(lang), lang)
        print_menu(lang)
        return 0
    try:
        if argv[0] not in COMMANDS and not argv[0].startswith("-") \
                and looks_like_url(argv[0]):
            a = build_bare_parser().parse_args(argv)
            lang = term.lang_of(getattr(a, "lang", None))
            a.urls = [u for x in a.urls for u in core.split_links(x)]
            if a.audio:
                mode, a.format = "audio", a.format or a.audio
                a.quality = a.quality or "best"
            else:
                mode = "video"
                a.quality = a.quality or a.video or "best"
                a.format = a.format or "mp3"
            a.audio = mode == "audio"
            return start_download(a, a.urls, mode, lang)
        ap = build_parser()
        a = ap.parse_args(argv)
        lang = term.lang_of(getattr(a, "lang", None))
        if not a.cmd:
            print_menu(lang)
            return 0
        return dispatch(a, lang)
    except KeyboardInterrupt:
        print()
        return 130
    except SystemExit:
        raise
    except Exception as e:
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e))[:400]
        err(msg, term.hint_for(msg))
        return 1


def dispatch(a, lang="en"):
    if a.cmd == "ui":
        from .server import serve
        frag = ""
        if getattr(a, "tab", None):
            frag = "#tab=" + a.tab
            if getattr(a, "settings_tab", None):
                frag += "&settings=" + a.settings_tab
            if getattr(a, "update_deps", False):
                frag += "&update=1"
            if getattr(a, "app_update", False):
                frag += "&appupdate=1"
        return serve(a.port, not a.no_open, use_window=not a.browser,
                     initial_hash=frag)
    if a.cmd == "tui":
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print_menu(lang)          # never hang a pipe waiting for keys
            return 0
        if not ensure_rich(a):
            print_menu(lang)
            return 0
        from . import tui
        apply_settings(a)
        return tui.run_tui(tui_engine(lang), lang)
    apply_settings(a)
    if a.cmd == "deps":
        return cmd_deps(a, lang)
    if a.cmd == "update":
        return cmd_update(a, lang)
    if a.cmd == "selftest":
        from . import selftest
        print("Tuneget self test (real downloads of tiny public files)")
        def prog(n, st, m):
            if st != "running":
                print(" %-4s %-26s %s" % (st, n, m))
        r = selftest.run(prog)
        bad = [x for x in r if x["status"] == "FAIL"]
        print("\n%d passed, %d skipped, %d failed" % (
            sum(x["status"] == "PASS" for x in r),
            sum(x["status"] == "SKIP" for x in r), len(bad)))
        return 1 if bad else 0
    if a.cmd in ("health", "doctor"):
        d = core.diagnostics()
        if getattr(a, "json", False):
            print(json.dumps(d, ensure_ascii=False))
            return 0 if d["ffmpeg"] else 1
        folder = ""
        try:
            folder = os.path.dirname(
                core.Store().db.execute("PRAGMA database_list").fetchone()[2])
        except Exception:
            pass
        term.print_renderable(term.doctor_table(d, folder, lang, core.SETTINGS))
        try:
            from . import update as app_update
            c = app_update.cached_result()
            if c and c.get("available"):
                print("  Tuneget %s is available (you have %s) -- "
                      "`tg update download` or Settings > Updates."
                      % (c["latest"], __version__))
            else:
                print("  Tuneget %s -- `tg update check` for app updates."
                      % __version__)
        except Exception:
            pass
        if not d["ffmpeg"]:
            err("ffmpeg is missing — downloads use the pre-merged/original "
                "audio fallback (best quality/mp3 need ffmpeg).",
                "Install it for your user (no admin): `tg deps install` "
                "· status: `tg deps`")
        return 0 if d["ffmpeg"] else 1
    if a.cmd == "media-refresh":
        print("✓ " + core.refresh_media_server(a.kind)["status"])
        return 0
    if a.cmd == "info":
        r = core.analyze(a.url)
        if a.json:
            print(json.dumps(r, indent=2, ensure_ascii=False))
            return 0
        print("%s  (%s%s%s)" % (r["title"], r["kind"],
              ", %d items" % r["count"] if r["count"] > 1 else "",
              ", " + term.fmt_t(r["duration"]) if r.get("duration") else ""))
        if r.get("uploader"):
            print(" by " + r["uploader"])
        if r["formats"] and term.HAVE_RICH:
            from rich.table import Table
            tb = Table(title="Formats — use: tuneget get URL --format-id ID",
                       border_style=term.MUTED, header_style="bold " + term.ACCENT2)
            tb.add_column("ID", style="bold " + term.ACCENT)
            tb.add_column("Format")
            for f in r["formats"]:
                tb.add_row(str(f["id"]), str(f["label"]))
            term.print_renderable(tb)
        if r["formats"] and not term.HAVE_RICH:
            for f in r["formats"]:
                print("   %s  %s" % (f["id"], f["label"]))
        for ch in r["chapters"]:
            print("   %s  %s" % (term.fmt_t(ch["start"]), ch["title"]))
        if r["subtitles"]:
            print(" Subtitles: " + ", ".join(r["subtitles"][:30]))
        for e in r["entries"][:15]:
            print("   • " + str(e["title"]))
        if r["count"] > 15:
            print("   ... and %d more" % (r["count"] - 15))
        return 0
    if a.cmd == "preview":
        urls = [u for x in a.urls for u in core.split_links(x)]
        if a.json:
            items = core.preview(urls)
            print(json.dumps({"items": items}, ensure_ascii=False))
            return 1 if items and all(i.get("error") for i in items) else 0
        items = cmd_preview(urls, lang)
        return 1 if items and all(i.get("error") for i in items) else 0
    if a.cmd == "search":
        rows = core.search_youtube(" ".join(a.words), a.n)
        if a.json:
            print(json.dumps({"items": rows}, ensure_ascii=False))
            return 0
        term.print_renderable(term.search_table(rows, lang))
        if a.pick and rows and sys.stdin.isatty():
            pick = input("Download number (Enter = none): ").strip()
            if pick.isdigit() and 1 <= int(pick) <= len(rows):
                ns = types.SimpleNamespace(
                    quality="best", format="mp3", bitrate="192", out=None,
                    jobs=3, subs=None, chapters=False, limit=None, at=None,
                    again=False, sponsorblock=None, template=None, preset=None,
                    proxy=None, fragments=None, trim=None, format_id=None,
                    json_events=False, no_notify=False, pick=False,
                    cookies=None, cookies_from_browser=None,
                    no_chapters=False, no_embed=False)
                return start_download(ns, [rows[int(pick) - 1]["url"]],
                                      "video", lang)
        return 0
    if a.cmd in ("history", "library"):
        st = core.Store()
        if a.clear:
            st.clear_history()
            print("✓ history cleared")
            return 0
        rows = st.history(a.n)
        if a.json:
            print(json.dumps({"items": rows}, ensure_ascii=False))
            return 0
        term.print_renderable(term.library_table(rows, lang))
        missing = [r for r in rows if r.get("file") and not os.path.exists(r["file"])]
        if missing:
            print("→ %d file(s) missing on disk — `tg retry` fetches them again."
                  % len(missing))
        return 0
    if a.cmd == "queue":
        specs = core.Store().load_queue()
        if a.json:
            print(json.dumps({"items": specs}, ensure_ascii=False))
            return 0
        jobs = [{"title": s.get("title") or s.get("url"), "state": "queued",
                 "pct": 0, "speed": 0, "eta": None} for s in specs]
        term.print_renderable(term.queue_table(jobs, lang))
        print("Note: Tuneget has no background daemon — this is the unfinished "
              "queue saved from the last session. `tg retry` resumes it; "
              "live progress shows in the window that is downloading (or the TUI).")
        return 0
    if a.cmd == "retry":
        store = core.Store()
        urls = retry_urls(store)
        if not urls:
            print("✓ Nothing to retry — library complete, saved queue empty.")
            return 0
        print("↻ Retrying %d item(s) (missing files + unfinished queue)…" % len(urls))
        a.again = True
        a.pick = False
        return start_download(a, urls, "audio" if a.audio else "video", lang,
                              pick_default=False)
    if a.cmd == "paste":
        urls = term.extract_urls(term.read_clipboard())
        if not urls:
            err("No YouTube/Spotify link on the clipboard.",
                "Copy a link first, then run `tg paste` — or paste it "
                "directly: tuneget <url>")
            return 1
        return start_download(a, urls, "audio" if a.audio else "video", lang)
    if a.cmd == "subs":
        return cmd_subs(a, lang)
    # get / audio / playlist / import
    if a.cmd == "audio":
        a.audio = True
    if a.cmd == "import":
        urls, res = core.parse_import_list(open(a.file, encoding="utf-8").read())
        for r in res:
            if r["status"] == "invalid":
                print("! line %s: %s" % (r["line"], r["message"]), file=sys.stderr)
        a.urls = urls
    else:
        a.urls = [u for x in a.urls for u in core.split_links(x)]
    if not a.urls:
        err("no links found", "Try: tg <url>  or  tg paste")
        return 1
    return start_download(a, a.urls, "audio" if a.audio else "video", lang,
                          pick_default=(a.cmd != "import"))


def cmd_subs(a, lang="en"):
    st = core.Store()
    m = core.Manager(3, store=st)
    sb = core.Subscriptions(m)
    if a.sub_cmd == "add":
        r = sb.add(a.url, a.every * 60, "audio" if a.audio else "video",
                   a.quality, a.format)
        print("✓ following %s. New videos download on 'tuneget subs check' "
              "or while 'tuneget subs watch' stays open." % r["title"])
        return 0
    if a.sub_cmd == "list" or not a.sub_cmd:
        rows = sb.list()
        if not rows:
            print("You follow nothing yet. Try: tuneget subs add URL")
            return 0
        for r in rows:
            lc = datetime.datetime.fromtimestamp(r["last_check"]).strftime(
                "%Y-%m-%d %H:%M") if r["last_check"] else "never"
            print(" %s %s  every %d min · last check %s\n      %s" % (
                r["id"], r["title"], r["interval"] // 60, lc, r["url"]))
        return 0
    if a.sub_cmd == "remove":
        sb.remove(a.id)
        print("✓ removed")
        return 0
    if a.sub_cmd == "check":
        tot = 0
        for r in [r for r in st.q("SELECT * FROM subs") if a.id in (None, r["id"])]:
            new = sb.check(r)
            tot += len(new)
            print(" %s: %s" % (r["title"], "%d new" % len(new) if new else "nothing new"))
        if tot:
            while any(x["state"] not in ("done", "error", "cancelled")
                      for x in m.snapshot()):
                time.sleep(1)
            for x in m.snapshot():
                print((" ✓ " if x["state"] == "done" else " ✗ ") + x["title"]
                      + " " + (x["error"] or ""))
        return 0
    if a.sub_cmd == "watch":
        print("✓ watching. Press Ctrl+C to stop.")
        while True:
            time.sleep(5)


if __name__ == "__main__":
    sys.exit(main())
