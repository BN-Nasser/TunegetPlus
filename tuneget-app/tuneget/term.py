"""Premium terminal rendering for Tuneget (Rich).

One place for colours, tables, progress, Arabic/English labels, clipboard,
desktop notifications and friendly error hints.  Everything degrades to
plain, colour-free text when stdout is not a TTY or NO_COLOR is set, so
pipes, logs and the JSON engine contract stay clean.

Arabic note: labels are translated, but most terminals do not do full
bidirectional shaping, so Arabic words may render left-to-right with
unjoined letters in some terminals.  That is a terminal limitation, not
something Tuneget can fix from inside; numbers/URLs stay LTR on purpose.
"""
import io, os, re, shutil, subprocess, sys

try:
    from . import deps as _deps
    _deps.activate_rich()  # user-managed rich (not bundled since 1.7.0)
except Exception:
    pass
try:
    from rich.console import Console, Group
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich.progress import (Progress, BarColumn, TextColumn,
                               TimeRemainingColumn, TransferSpeedColumn)
    HAVE_RICH = True
except Exception:  # pragma: no cover - rich is a declared dependency
    HAVE_RICH = False

ACCENT = "#f5a623"      # Tuneget amber
ACCENT2 = "#ffd479"
MUTED = "grey62"
OK, BAD, WARN = "green3", "red3", "yellow3"

STR = {
 "en": dict(download="Download", preview="Preview", search="Search",
   library="Library", queue="Queue", doctor="Doctor", help="Help",
   paste="Paste from clipboard", retry="Retry missing / failed",
   quit="Quit", title="Title", kind="Kind", items="Items", duration="Duration",
   channel="Channel", url="URL", state="State", progress="Progress",
   speed="Speed", eta="Left", size="Size", file="File", when="When",
   check="Check", status="Status", detail="Detail", ready="ready",
   missing="missing", optional="optional",
   tagline="YouTube + Spotify, beautifully, from your terminal.",
   hint_keys="↑↓/jk move · Enter open · d download · p preview · s search · "
             "l library · h doctor · v paste · a عربي/EN · ? help · q quit",
   nothing="Nothing here yet.", already="Already in your library",
   again_hint="use --again to download it anyway",
   finished="downloaded", failed="failed", folder="folder",
   embed_on="metadata + cover embedded", chapters_on="chapter markers embedded"),
 "ar": dict(download="تنزيل", preview="معاينة", search="بحث",
   library="المكتبة", queue="قائمة الانتظار", doctor="فحص الجهاز", help="مساعدة",
   paste="لصق من الحافظة", retry="إعادة الناقص / الفاشل",
   quit="خروج", title="العنوان", kind="النوع", items="عناصر", duration="المدة",
   channel="القناة", url="الرابط", state="الحالة", progress="التقدم",
   speed="السرعة", eta="المتبقي", size="الحجم", file="الملف", when="متى",
   check="الفحص", status="الحالة", detail="التفاصيل", ready="جاهز",
   missing="ناقص", optional="اختياري",
   tagline="يوتيوب وسبوتيفاي من التيرمنال، بشكل يليق.",
   hint_keys="↑↓/jk تنقّل · Enter فتح · d تنزيل · p معاينة · s بحث · "
             "l مكتبة · h فحص · v لصق · a عربي/EN · ? مساعدة · q خروج",
   nothing="لسه مفيش حاجة هنا.", already="موجود أصلًا في مكتبتك",
   again_hint="استخدم --again لو عايز تنزّله تاني",
   finished="اتنزّل", failed="فشل", folder="المجلد",
   embed_on="البيانات والغلاف مضمّنين", chapters_on="علامات الفصول مضمّنة"),
}


def t(lang, key):
    return STR.get(lang, STR["en"]).get(key, STR["en"].get(key, key))


def lang_of(value=None):
    v = (value or os.environ.get("TUNEGET_LANG") or "en").lower()
    return "ar" if v.startswith("ar") else "en"


def is_tty(stream=None):
    try:
        return bool((stream or sys.stdout).isatty())
    except Exception:
        return False


def plain_mode(stream=None):
    return (not HAVE_RICH) or bool(os.environ.get("NO_COLOR")) or not is_tty(stream)


def make_console(stream=None, width=None, record=False):
    """Rich console; colour only on a real TTY without NO_COLOR."""
    if not HAVE_RICH:
        return None
    tty = is_tty(stream) and not os.environ.get("NO_COLOR")
    return Console(file=stream or sys.stdout, width=width,
                   force_terminal=tty, no_color=not tty,
                   highlight=False, record=record, legacy_windows=False)


def render_text(renderable, width=100):
    """Render any Rich object to plain text (no ANSI) — tests, pipes, logs."""
    if not HAVE_RICH:
        return str(renderable)
    buf = io.StringIO()
    Console(file=buf, width=width, force_terminal=False, no_color=True,
            highlight=False).print(renderable)
    return buf.getvalue()


def print_renderable(renderable, stream=None, width=None):
    con = make_console(stream, width)
    if con is None:
        print(render_text(renderable), file=stream or sys.stdout)
    else:
        con.print(renderable)


# ---------------------------------------------------------------- formatting
def fmt_t(s):
    if s is None:
        return "--:--"
    s = int(s)
    if s >= 3600:
        return "%d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60)
    return "%02d:%02d" % (s // 60, s % 60)


def fmt_b(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return ("%.0f %s" % (n, u)) if u == "B" else ("%.1f %s" % (n, u))
        n /= 1024


def bar_text(pct, width=18):
    pct = max(0.0, min(100.0, float(pct or 0)))
    filled = int(round(width * pct / 100.0))
    return "█" * filled + "░" * (width - filled)


def state_label(state, lang="en"):
    icons = {"done": "✓", "error": "✗", "cancelled": "✗", "downloading": "↓",
             "processing": "⚙", "queued": "…", "scheduled": "◷", "paused": "⏸"}
    return "%s %s" % (icons.get(state, "•"), state)


class _PlainTable:
    """rich-free table: same add_column/add_row API, plain text out.
    rich is external since 1.7.0, so the CLI must work without it."""

    def __init__(self, title=""):
        self.title = title
        self.cols = []
        self.rows = []
        self.caption = None
        self.caption_style = None

    def add_column(self, name="", **kw):
        self.cols.append(str(name))

    def add_row(self, *cells):
        self.rows.append([re.sub(r"\[[^\]]*\]", "", str(c))
                          for c in cells])

    def __str__(self):
        lines = [self.title] if self.title else []
        if self.cols:
            lines.append("  ".join(self.cols))
        for row in self.rows:
            lines.append("  ".join(row))
        if self.caption:
            lines.append(str(self.caption))
        return "\n".join(lines)


def _table(title, lang="en"):
    if not HAVE_RICH:
        return _PlainTable(title)
    tb = Table(title=title, title_style="bold " + ACCENT, border_style=MUTED,
               header_style="bold " + ACCENT2, expand=False, pad_edge=True)
    return tb


def header(version, lang="en"):
    if not HAVE_RICH:
        return "♪ Tuneget %s — %s" % (version, t(lang, "tagline"))
    body = Group(
        Text("♪  Tuneget  %s" % version, style="bold " + ACCENT),
        Text(t(lang, "tagline"), style=MUTED))
    return Panel(body, border_style=ACCENT, padding=(0, 2))


# ------------------------------------------------------------------- tables
def preview_table(items, lang="en"):
    tb = _table("♪ " + t(lang, "preview"), lang)
    for col in ("#", t(lang, "title"), t(lang, "kind"), t(lang, "items"),
                t(lang, "duration")):
        tb.add_column(col, overflow="ellipsis", max_width=52 if col == t(lang, "title") else None)
    total = 0
    for i, x in enumerate(items, 1):
        if x.get("error"):
            tb.add_row(str(i), "[%s]✗ %s[/]" % (BAD, x.get("url", "")),
                       "error", "—", str(x["error"])[:60])
            continue
        n = x.get("count") or 1
        total += n
        extra = ""
        if x.get("chapters"):
            extra = " · %d ch" % len(x["chapters"])
        tb.add_row(str(i), str(x.get("title") or x.get("url", "")),
                   str(x.get("kind", "video")) + extra, str(n),
                   fmt_t(x.get("duration")) if x.get("duration") else "—")
    tb.caption = "%d link(s) · %d item(s)" % (len(items), total)
    tb.caption_style = MUTED
    return tb


def search_table(rows, lang="en"):
    tb = _table("♪ " + t(lang, "search"), lang)
    tb.add_column("#", justify="right")
    tb.add_column(t(lang, "title"), overflow="ellipsis", max_width=56)
    tb.add_column(t(lang, "channel"), overflow="ellipsis", max_width=24)
    tb.add_column(t(lang, "duration"), justify="right")
    tb.add_column(t(lang, "url"), style=MUTED, overflow="ellipsis", max_width=44)
    for i, x in enumerate(rows, 1):
        tb.add_row(str(i), str(x.get("title") or ""), str(x.get("channel") or "—"),
                   fmt_t(x.get("duration")) if x.get("duration") else "—",
                   str(x.get("url") or ""))
    if not rows:
        tb.add_row("—", t(lang, "nothing"), "", "", "")
    return tb


def library_table(rows, lang="en"):
    import datetime
    tb = _table("♪ " + t(lang, "library"), lang)
    tb.add_column(t(lang, "when"))
    tb.add_column(t(lang, "title"), overflow="ellipsis", max_width=50)
    tb.add_column(t(lang, "size"), justify="right")
    tb.add_column(t(lang, "file"), style=MUTED, overflow="ellipsis", max_width=46)
    for r in rows:
        when = ""
        if r.get("done_at"):
            when = datetime.datetime.fromtimestamp(r["done_at"]).strftime("%Y-%m-%d %H:%M")
        gone = "" if (r.get("file") and os.path.exists(r["file"])) else "  [%s]missing file[/]" % WARN
        tb.add_row(when, str(r.get("title") or "") + gone,
                   fmt_b(r.get("size")), str(r.get("file") or ""))
    if not rows:
        tb.add_row("—", t(lang, "nothing"), "", "")
    return tb


def queue_table(jobs, lang="en"):
    tb = _table("♪ " + t(lang, "queue"), lang)
    tb.add_column(t(lang, "title"), overflow="ellipsis", max_width=42)
    tb.add_column(t(lang, "state"))
    tb.add_column(t(lang, "progress"))
    tb.add_column(t(lang, "speed"), justify="right")
    tb.add_column(t(lang, "eta"), justify="right")
    for j in jobs:
        pct = float(j.get("pct") or 0)
        speed = (fmt_b(j["speed"]) + "/s") if j.get("speed") else "—"
        tb.add_row(str(j.get("title") or j.get("url") or ""),
                   state_label(j.get("state", "queued"), lang),
                   "[%s]%s[/] %5.1f%%" % (ACCENT, bar_text(pct), pct),
                   speed, fmt_t(j.get("eta")) if j.get("eta") else "—")
    if not jobs:
        tb.add_row(t(lang, "nothing"), "", "", "", "")
    return tb


def doctor_table(diag, data_folder="", lang="en", settings=None):
    tb = _table("♪ " + t(lang, "doctor"), lang)
    tb.add_column(t(lang, "check"))
    tb.add_column(t(lang, "status"))
    tb.add_column(t(lang, "detail"), style=MUTED, overflow="ellipsis", max_width=64)

    def row(name, ok, detail, optional=False):
        if ok:
            mark = "[%s]✓ %s[/]" % (OK, t(lang, "ready"))
        elif optional:
            mark = "[%s]○ %s[/]" % (WARN, t(lang, "optional"))
        else:
            mark = "[%s]✗ %s[/]" % (BAD, t(lang, "missing"))
        tb.add_row(name, mark, str(detail or ""))

    row("yt-dlp", bool(diag.get("yt_dlp")),
        ("%s (%s)" % (diag.get("yt_dlp"),
                      diag.get("yt_dlp_source") or "existing"))
        if diag.get("yt_dlp") else
        "not bundled: `tg deps install` (user install, auto-updated)")
    row("ffmpeg", bool(diag.get("ffmpeg")),
        ("%s (%s) %s" % (diag.get("ffmpeg_version") or "",
                         diag.get("ffmpeg_source") or "",
                         diag.get("ffmpeg_path") or ""))
        if diag.get("ffmpeg") else
        "not bundled: `tg deps install` (user install, auto-updated)")
    dep = diag.get("deps") or {}
    if dep:
        row("deps auto-update", bool(dep.get("auto_update")),
            "folder: %s" % (dep.get("root") or ""), optional=True)
    row("node", bool(diag.get("node")),
        "" if diag.get("node") else "optional, helps some YouTube links", optional=True)
    sp = dep.get("spotdl") or {}
    row("spotdl", bool(diag.get("spotdl")),
        ("%s (%s) %s" % (diag.get("spotdl"), sp.get("source") or "",
                         sp.get("path") or ""))
        if diag.get("spotdl") else
        "not bundled; Spotify only: `tg deps install spotdl`",
        optional=True)
    rc = dep.get("rich") or {}
    row("rich", bool(rc.get("found")),
        ("%s (%s)" % (rc.get("version"), rc.get("source") or ""))
        if rc.get("found") else
        "not bundled; dashboard only: `tg deps install rich`",
        optional=True)
    row("NVENC", bool(diag.get("nvenc")), "NVIDIA encoder", optional=True)
    row("VAAPI", bool(diag.get("vaapi")), "Intel/AMD encoder", optional=True)
    s = settings or {}
    row("metadata+cover", s.get("embed", True) is not False,
        t(lang, "embed_on") + " (default on; --no-embed to skip)")
    row("chapters", s.get("chapters", True) is not False,
        t(lang, "chapters_on") + " (default on; --no-chapters to skip)")
    if data_folder:
        tb.caption = "Data folder: %s" % data_folder
        tb.caption_style = MUTED
    return tb


def menu_panel(version, lang="en", selected=0):
    entries = menu_entries(lang)
    if not HAVE_RICH:
        lines = ["♪ Tuneget %s — %s" % (version, t(lang, "tagline")), ""]
        for i, (key, label, desc) in enumerate(entries):
            lines.append("%s [%s] %-26s %s"
                         % ("▸" if i == selected else " ", key, label, desc))
        lines += ["", t(lang, "hint_keys")]
        return "\n".join(lines)
    lines = []
    for i, (key, label, desc) in enumerate(entries):
        marker = "▸" if i == selected else " "
        style = "bold " + ACCENT if i == selected else ""
        lines.append(Text("%s [%s] %-26s %s" % (marker, key, label, desc), style=style))
    lines.append(Text(""))
    lines.append(Text(t(lang, "hint_keys"), style=MUTED))
    return Panel(Group(Text("♪  Tuneget  %s" % version, style="bold " + ACCENT),
                       Text(t(lang, "tagline"), style=MUTED), Text(""), *lines),
                 border_style=ACCENT, padding=(1, 2), title="♪ Tuneget")


def menu_entries(lang="en"):
    return [
        ("d", t(lang, "download"), "paste a YouTube / Spotify link"),
        ("p", t(lang, "preview"), "look before you download"),
        ("s", t(lang, "search"), "search YouTube"),
        ("v", t(lang, "paste"), "detect a link on the clipboard"),
        ("l", t(lang, "library"), "what you already have"),
        ("r", t(lang, "retry"), "missing files + unfinished queue"),
        ("h", t(lang, "doctor"), "ffmpeg / yt-dlp / spotdl check"),
        ("?", t(lang, "help"), "every command + examples"),
        ("q", t(lang, "quit"), ""),
    ]


def help_panel(lang="en"):
    lines = [
        ("tg <url>", "just download it — YouTube or Spotify, sensible defaults (tuneget also works)"),
        ("tg audio <url>", "audio only, mp3 — or tg <url> --audio m4a"),
        ("tg playlist <url>", "whole playlist, preview first"),
        ("tg <url> --audio mp3", "audio only (mp3/m4a/opus) · --video 1080 for quality"),
        ("tg <url> --pick", "choose items, quality, chapters, subtitles first"),
        ("tg paste", "download the link on your clipboard"),
        ("tg preview <url>", "title, kind, item count, chapters"),
        ("tg search words", "search YouTube, numbered links"),
        ("tg library", "downloaded items (alias: history)"),
        ("tg queue", "unfinished queue saved from last session"),
        ("tg retry", "re-download missing files / unfinished items"),
        ("tg doctor", "health check (alias: health)"),
        ("tg deps", "ffmpeg/yt-dlp/spotdl/rich status · `tg deps install|update|check`"),
        ("tg tui", "this dashboard · tg alone opens it in a terminal"),
        ("tg get <url> …", "full power: --at 03:00 schedule · --limit 500 KB/s ·"),
        ("", "--preset clean|artist-title|date-title|channel-title|numbered ·"),
        ("", "--subs en,ar · --sponsorblock remove · --trim 01:30-04:00"),
        ("--lang ar", "Arabic labels (or press a in the TUI) · NO_COLOR = plain"),
    ]
    tb = _table("♪ " + t(lang, "help"), lang)
    tb.add_column("Command", style="bold " + ACCENT2)
    tb.add_column("What it does")
    for a, b in lines:
        tb.add_row(a, b)
    return tb


def error_panel(message, hint="", lang="en"):
    if not HAVE_RICH:
        return "✗ %s%s" % (message, ("\n→ " + hint) if hint else "")
    body = [Text("✗ " + str(message), style="bold " + BAD)]
    if hint:
        body.append(Text("→ " + hint, style=WARN))
    return Panel(Group(*body), border_style=BAD, padding=(0, 2))


# ------------------------------------------------------------- error hints
_HINTS = [
    ("not a bot", "YouTube wants proof you are human: retry with "
                  "--cookies-from-browser chrome (or --cookies cookies.txt)."),
    ("private", "This video/playlist is private. Make it public/unlisted, "
                "or pass --cookies-from-browser chrome if it is yours."),
    ("unavailable", "The link is unavailable (removed, region-locked or wrong). "
                    "Check it in a browser, then `tg preview <url>`."),
    ("ffmpeg exited", "ffmpeg ran but could not finish this file "
                      "(often a network hiccup while trimming/merging). "
                      "Run `tg retry`; if it keeps failing, try another "
                      "quality or container (mkv)."),
    ("ffmpeg", "ffmpeg is not bundled. Install it for your user: "
               "`tg deps install` (verified download, auto-updated, no "
               "admin), or use a system ffmpeg. Then `tg doctor`."),
    ("spotdl", "Spotify needs spotdl (not bundled): `tg deps install "
               "spotdl` installs it for your user. Then `tg doctor`."),
    ("network", "Network hiccup — check the connection and run `tg retry`."),
    ("timed out", "Network hiccup — check the connection and run `tg retry`."),
    ("certificate_verify_failed", "TLS certificate check failed "
     "(proxy/antivirus interception or a wrong system clock). Check "
     "the connection, then `tg retry`."),
    ("age-restricted", "Age-restricted: retry with "
                       "--cookies-from-browser chrome."),
    ("confirm your age", "Age-restricted: retry with "
                         "--cookies-from-browser chrome."),
]


def hint_for(error):
    e = str(error or "").lower()
    for needle, hint in _HINTS:
        if needle in e:
            return hint
    return "Run `tg doctor` to check this machine, `tg preview <url>` to check the link."


# ------------------------------------------------------------------ presets
PRESETS = {
    "clean": "%(title)s",
    "artist-title": "%(artist,uploader)s - %(title)s",
    "date-title": "%(upload_date>%Y-%m-%d)s %(title)s",
    "channel-title": "%(uploader)s - %(title)s",
    "numbered": "%(playlist_index)03d - %(title)s",
}


def preset_template(name):
    if not name:
        return None
    if name not in PRESETS:
        raise ValueError("unknown preset %r (choose: %s)"
                         % (name, ", ".join(sorted(PRESETS))))
    return PRESETS[name]


# ---------------------------------------------------------------- clipboard
_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+|open\.spotify\.com/\S+|"
                     r"(?:www\.)?(?:youtube\.com|youtu\.be)/\S+", re.I)


def extract_urls(text):
    out = []
    for m in _URL_RE.findall(text or ""):
        u = m.rstrip(".,;")
        if not u.startswith("http"):
            u = "https://" + u
        if u not in out:
            out.append(u)
    return out


def read_clipboard():
    """Best-effort clipboard text, or '' when no tool is available."""
    cmds = []
    if sys.platform == "darwin":
        cmds = [["pbpaste"]]
    elif os.name == "nt":
        cmds = [["powershell", "-NoProfile", "-Command", "Get-Clipboard"]]
    else:
        if os.environ.get("WAYLAND_DISPLAY"):
            cmds.append(["wl-paste", "--no-newline"])
        cmds += [["xclip", "-selection", "clipboard", "-o"],
                 ["xsel", "--clipboard", "--output"]]
    for cmd in cmds:
        if shutil.which(cmd[0]):
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
                if r.returncode == 0 and r.stdout.strip():
                    return r.stdout
            except Exception:
                pass
    return ""


# -------------------------------------------------------------- notification
def notify(title, body):
    """Desktop notification when the OS offers one; silent no-op otherwise."""
    try:
        if sys.platform == "darwin" and shutil.which("osascript"):
            subprocess.run(["osascript", "-e",
                            'display notification %r with title %r' % (body, title)],
                           capture_output=True, timeout=5)
            return True
        if os.name != "nt" and shutil.which("notify-send"):
            subprocess.run(["notify-send", "-a", "Tuneget", title, body],
                           capture_output=True, timeout=5)
            return True
    except Exception:
        pass
    return False


# ----------------------------------------------------------------- progress
class DownloadProgress:
    """Live Rich progress on a TTY; plain milestone lines otherwise."""

    def __init__(self, lang="en", stream=None):
        self.lang = lang
        self.stream = stream or sys.stdout
        self.live = HAVE_RICH and is_tty(self.stream) and not os.environ.get("NO_COLOR")
        self._tasks = {}
        self._seen = {}
        self.progress = None
        if self.live:
            self.progress = Progress(
                TextColumn("[bold %s]{task.description}" % ACCENT),
                BarColumn(bar_width=28, complete_style=ACCENT,
                          finished_style=OK),
                TextColumn("{task.percentage:>5.1f}%"),
                TransferSpeedColumn(), TimeRemainingColumn(),
                console=make_console(self.stream), transient=False)

    def __enter__(self):
        if self.progress:
            self.progress.start()
        return self

    def __exit__(self, *exc):
        if self.progress:
            self.progress.stop()
        return False

    def update(self, jobs):
        if self.progress:
            for j in jobs:
                if j["state"] not in ("downloading", "processing", "queued",
                                      "scheduled", "paused"):
                    if j["id"] in self._tasks:
                        self.progress.update(self._tasks.pop(j["id"]),
                                             completed=100, description=j["title"][:44])
                    continue
                if j["id"] not in self._tasks:
                    self._tasks[j["id"]] = self.progress.add_task(
                        j["title"][:44], total=100)
                self.progress.update(self._tasks[j["id"]],
                                     completed=float(j.get("pct") or 0))
        else:
            done = sum(j["state"] == "done" for j in jobs)
            for j in jobs:
                key = (j["state"], int(float(j.get("pct") or 0) // 25))
                if self._seen.get(j["id"]) != key and j["state"] in (
                        "downloading", "processing", "done", "error", "cancelled"):
                    self._seen[j["id"]] = key
                    if j["state"] in ("downloading", "done", "error"):
                        print("[%d/%d] %s: %s" % (done, len(jobs),
                                                   j["state"], j["title"]),
                              file=self.stream, flush=True)
