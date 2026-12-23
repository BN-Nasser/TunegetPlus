"""Tuneget terminal dashboard (Rich, keyboard-first, headless-testable).

The state machine (`State` + `handle_key`) is pure: no I/O, no engine.
`run_tui(engine)` wires it to a real terminal.  `engine` is a small
namespace of callables supplied by cli.py:

    preview(urls) -> items          search(words, n) -> rows
    history(n) -> rows              diagnostics() -> dict
    download(urls, opts) -> jobs    (opts: mode/quality/format/subs/…)
    clipboard_urls() -> [url]       retry() -> jobs
    queue() -> saved specs          version, data_folder, settings

Keys: ↑↓/jk move · Enter open/confirm · d download · p preview · s search
l library · h doctor · v paste clipboard · r retry · a Arabic/English
? help · q quit.  Picker (`tg <link>` on a terminal): Space pick item,
A all/none, R range (1-5,8), m video/audio, ←→ quality (with sizes),
f format, b bitrate, o output folder, c chapters, e metadata,
u subtitles, t schedule, x speed, Enter approve & download, q cancel.
"""
import re, sys, time
from dataclasses import dataclass, field

from . import term

QUALITIES = ["best", "2160", "1440", "1080", "720", "480", "360"]
AUDIO_FORMATS = ["mp3", "m4a", "opus"]
SCHEDULES = [None, "01:00", "03:00", "06:00"]
SPEEDS = [None, 2000, 1000, 500, 200]          # KB/s
BITRATES = ["128", "192", "256", "320"]
CONTAINERS = ["mp4", "mkv"]
SUB_CHOICES = [None, "en", "ar", "en,ar"]
SCREENS = ["dashboard", "picker", "queue", "library", "doctor", "help",
           "preview", "search"]


@dataclass
class State:
    lang: str = "en"
    screen: str = "dashboard"
    menu_index: int = 0
    items: list = field(default_factory=list)      # picker/preview/search rows
    selected: set = field(default_factory=set)
    cursor: int = 0
    mode: str = "video"                            # video | audio
    quality_index: int = 0
    audio_index: int = 0
    chapters: bool = True
    embed: bool = True
    subs_index: int = 0
    schedule_index: int = 0
    speed_index: int = 0
    urls: list = field(default_factory=list)
    title: str = ""                                # picker header
    kind: str = ""                                 # video|playlist|spotify
    uploader: str = ""
    formats: list = field(default_factory=list)    # analyze() formats w/ sizes
    folder: str = ""                               # output folder
    bitrate_index: int = 1                         # 192 kbps
    container_index: int = 0                       # mp4
    explicit_selection: bool = False               # empty set really = none
    jobs: list = field(default_factory=list)
    message: str = ""
    running: bool = True

    def quality_options(self):
        """[(quality, label, approx_bytes|None)] — real sizes when known."""
        by_h = {}
        for f in self.formats or []:
            h = f.get("height")
            if not h:
                continue
            cur = by_h.get(h)
            if cur is None or (f.get("size") or 0) > (cur.get("size") or 0):
                by_h[h] = f
        if not by_h:
            return [(q, "Best" if q == "best" else q + "p", None)
                    for q in QUALITIES]
        opts = []
        for h in sorted(by_h, reverse=True):
            f = by_h[h]
            label = "%dp" % h + (" %g fps" % f["fps"] if f.get("fps") else "")
            opts.append((str(h), label, f.get("size")))
        top = opts[0]
        return [("best", "Best (%s)" % top[1], top[2])] + opts

    @property
    def quality(self):
        opts = self.quality_options()
        return opts[self.quality_index % len(opts)][0]

    @property
    def bitrate(self):
        return BITRATES[self.bitrate_index % len(BITRATES)]

    @property
    def container(self):
        return CONTAINERS[self.container_index % len(CONTAINERS)]

    def selected_count(self):
        if self.explicit_selection:
            return len(self.selected)
        return len(self.selected) if self.selected else len(self.items)

    def est_audio_bytes(self):
        """Rough audio size for the chosen items at the chosen bitrate."""
        rows = [r for i, r in enumerate(self.items)
                if (i in self.selected if self.explicit_selection
                    else (not self.selected or i in self.selected))]
        dur = sum(r.get("duration") or 0 for r in rows)
        return int(dur * int(self.bitrate) * 1000 / 8) if dur else None

    @property
    def audio_format(self):
        return AUDIO_FORMATS[self.audio_index % len(AUDIO_FORMATS)]

    def download_opts(self):
        return {"mode": self.mode, "quality": self.quality,
                "format": self.audio_format, "bitrate": self.bitrate,
                "container": self.container, "folder": self.folder or None,
                "chapters": self.chapters,
                "embed": self.embed,
                "subs": SUB_CHOICES[self.subs_index % len(SUB_CHOICES)],
                "at": SCHEDULES[self.schedule_index % len(SCHEDULES)],
                "limit": SPEEDS[self.speed_index % len(SPEEDS)]}

    def chosen_urls(self):
        if self.explicit_selection:
            rows = [r for i, r in enumerate(self.items) if i in self.selected]
            return [r.get("url") for r in rows if r.get("url")]
        rows = [r for i, r in enumerate(self.items)
                if not self.selected or i in self.selected]
        return [r.get("url") for r in rows if r.get("url")] or list(self.urls)


_MENU_ACTIONS = ["download", "preview", "search", "paste", "library",
                 "retry", "doctor", "help", "quit"]
_SHORTCUTS = {"d": "download", "p": "preview", "s": "search", "v": "paste",
              "l": "library", "r": "retry", "h": "doctor", "?": "help",
              "q": "quit"}


def handle_key(st, key):
    """Pure key handling. Returns an action name for the runner, or None."""
    key = {"\r": "enter", "\n": "enter", "\x1b": "esc",
           " ": "space"}.get(key, key)
    if key == "a" and st.screen != "picker":
        st.lang = "ar" if st.lang == "en" else "en"
        return None
    if st.screen == "picker":
        return _picker_key(st, key)
    if key in ("q", "esc") and st.screen == "dashboard":
        st.running = False
        return "quit"
    if key in ("q", "esc"):
        st.screen = "dashboard"
        return None
    if st.screen == "dashboard":
        n = len(_MENU_ACTIONS)
        if key in ("down", "j"):
            st.menu_index = (st.menu_index + 1) % n
            return None
        if key in ("up", "k"):
            st.menu_index = (st.menu_index - 1) % n
            return None
        if key == "enter":
            return _activate(st, _MENU_ACTIONS[st.menu_index])
        if key in _SHORTCUTS:
            return _activate(st, _SHORTCUTS[key])
        return None
    # result screens: shortcuts still work, arrows scroll the cursor
    if key in ("down", "j"):
        st.cursor = min(st.cursor + 1, max(0, len(st.items) - 1))
    elif key in ("up", "k"):
        st.cursor = max(0, st.cursor - 1)
    elif key in _SHORTCUTS:
        return _activate(st, _SHORTCUTS[key])
    return None


def _activate(st, action):
    if action == "quit":
        st.running = False
    elif action in ("library", "doctor", "help"):
        st.screen = action
    return action


def parse_selection(text, n):
    """'all' | 'none' | '1-5,8,10-12' -> set of 0-based indices, or None."""
    s = (text or "").strip().lower()
    if s in ("all", "*", "الكل"):
        return set(range(n))
    if s in ("none", "0", "لا شيء"):
        return set()
    if not s:
        return None
    out = set()
    for part in re.split(r"[,\s]+", s):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)-(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > b:
                a, b = b, a
            out.update(range(a - 1, b))
        elif part.isdigit():
            out.add(int(part) - 1)
        else:
            return None
    return {i for i in out if 0 <= i < n} or None


def _picker_key(st, key):
    if key in ("q", "esc"):
        st.screen = "dashboard"
        return "cancel-picker"
    if key in ("down", "j"):
        st.cursor = min(st.cursor + 1, max(0, len(st.items) - 1))
    elif key in ("up", "k"):
        st.cursor = max(0, st.cursor - 1)
    elif key == "G":
        st.cursor = max(0, len(st.items) - 1)
    elif key == "g":
        st.cursor = 0
    elif key == "space" and st.items:
        if not st.explicit_selection and not st.selected:
            st.selected = set(range(len(st.items)))   # was implicit "all"
        st.explicit_selection = True
        st.selected.symmetric_difference_update({st.cursor})
    elif key == "A":                       # select all / none
        st.explicit_selection = True
        st.selected = set() if st.selected_count() == len(st.items) \
            else set(range(len(st.items)))
    elif key in ("R", "r"):
        return "range-prompt"
    elif key == "o":
        return "folder-prompt"
    elif key == "m":
        st.mode = "audio" if st.mode == "video" else "video"
    elif key == "v":
        st.mode = "video"
    elif key in ("right", "l"):
        if st.mode == "video":
            st.quality_index = (st.quality_index + 1) % len(st.quality_options())
        else:
            st.audio_index = (st.audio_index + 1) % len(AUDIO_FORMATS)
    elif key in ("left", "h"):
        if st.mode == "video":
            st.quality_index = (st.quality_index - 1) % len(st.quality_options())
        else:
            st.audio_index = (st.audio_index - 1) % len(AUDIO_FORMATS)
    elif key == "f":                       # format: mp4/mkv or mp3/m4a/opus
        if st.mode == "video":
            st.container_index = (st.container_index + 1) % len(CONTAINERS)
        else:
            st.audio_index = (st.audio_index + 1) % len(AUDIO_FORMATS)
    elif key == "b":                       # audio bitrate
        st.bitrate_index = (st.bitrate_index + 1) % len(BITRATES)
    elif key == "c":
        st.chapters = not st.chapters
    elif key == "e":
        st.embed = not st.embed
    elif key == "u":
        st.subs_index = (st.subs_index + 1) % len(SUB_CHOICES)
    elif key == "t":
        st.schedule_index = (st.schedule_index + 1) % len(SCHEDULES)
    elif key == "x":
        st.speed_index = (st.speed_index + 1) % len(SPEEDS)
    elif key == "a":
        st.lang = "ar" if st.lang == "en" else "en"
    elif key == "enter":
        if st.items and st.selected_count() == 0:
            st.message = "Nothing selected — Space picks an item, A selects all."
            return None
        st.message = ""
        st.screen = "queue"
        return "confirm-download"
    return None


# ------------------------------------------------------------------ renders
def render(st, engine=None):
    """Rich renderable for the current screen (also used for screenshots)."""
    from rich.console import Group
    from rich.panel import Panel
    from rich.text import Text
    lang = st.lang
    if st.screen == "dashboard":
        body = term.menu_panel(getattr(engine, "version", ""), lang,
                               st.menu_index)
    elif st.screen == "picker":
        body = picker_panel(st)
    elif st.screen == "queue":
        body = term.queue_table(st.jobs, lang)
    elif st.screen == "library":
        body = term.library_table(st.items, lang)
    elif st.screen == "doctor":
        diag = getattr(st, "diag", {}) or {}
        body = term.doctor_table(diag, getattr(engine, "data_folder", ""),
                                 lang, getattr(engine, "settings", None))
    elif st.screen == "help":
        body = term.help_panel(lang)
    elif st.screen == "preview":
        body = term.preview_table(st.items, lang)
    elif st.screen == "search":
        body = term.search_table(st.items, lang)
    else:
        body = term.menu_panel(getattr(engine, "version", ""), lang,
                               st.menu_index)
    if st.message:
        return Group(body, Text(st.message, style=term.WARN))
    return body


def picker_panel(st):
    """Smart picker: what it is, items, mode/quality+size/format/folder, approve."""
    from rich.console import Group
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    lang, ar = st.lang, st.lang == "ar"
    o = st.download_opts()
    n, chosen = len(st.items), st.selected_count()
    head = Text()
    head.append(st.title or (st.items[0].get("title") if st.items else "Tuneget"),
                style="bold " + term.ACCENT2)
    meta = []
    if st.kind:
        meta.append({"video": "فيديو" if ar else "Video",
                     "playlist": "قائمة تشغيل" if ar else "Playlist",
                     "spotify": "Spotify"}.get(st.kind, st.kind))
    if n > 1:
        meta.append(("%d عنصر" if ar else "%d items") % n)
    if st.uploader:
        meta.append(st.uploader)
    total = sum(r.get("duration") or 0 for r in st.items)
    if total:
        meta.append(term.fmt_t(total))
    if meta:
        head.append("\n" + " · ".join(meta), style=term.MUTED)

    tb = Table(border_style=term.MUTED, header_style="bold " + term.ACCENT2)
    tb.add_column("", width=3, no_wrap=True)
    tb.add_column("#", justify="right", width=4, no_wrap=True)
    tb.add_column(term.t(lang, "title"), overflow="ellipsis", width=62,
                  no_wrap=True)
    tb.add_column(term.t(lang, "duration"), justify="right", width=9,
                  no_wrap=True)
    window = 12
    lo = min(max(0, st.cursor - window // 2), max(0, n - window))
    for i in range(lo, min(n, lo + window)):
        r = st.items[i]
        picked = (i in st.selected) if st.explicit_selection \
            else (not st.selected or i in st.selected)
        mark = "☑" if picked else "☐"
        cursor = "▸" if i == st.cursor else " "
        style = "bold " + term.ACCENT if i == st.cursor else ""
        tb.add_row(Text(cursor + mark, style=style), str(i + 1),
                   Text(str(r.get("title") or r.get("url") or ""), style=style),
                   term.fmt_t(r.get("duration")) if r.get("duration") else "—")
    if n > window:
        tb.caption = ("عرض %d–%d من %d · ↑↓ للتمرير" if ar else
                      "showing %d–%d of %d · ↑↓ scroll") % (
                          lo + 1, min(n, lo + window), n)

    def chip(label, active):
        return Text(" %s " % label,
                    style=("bold black on " + term.ACCENT) if active
                    else term.MUTED)
    mode_line = Text(("النوع: " if ar else "Type:   "))
    mode_line.append_text(chip("🎬 " + ("فيديو" if ar else "Video"),
                               o["mode"] == "video"))
    mode_line.append("  ")
    mode_line.append_text(chip("🎵 " + ("صوت" if ar else "Audio"),
                               o["mode"] == "audio"))
    mode_line.append("   (m)", style=term.MUTED)

    if o["mode"] == "video":
        q_line = Text(("الجودة: " if ar else "Quality:"))
        for idx, (q, label, size) in enumerate(st.quality_options()):
            q_line.append("  ")
            q_line.append_text(chip(
                label + ((" · ~" + term.fmt_b(size)) if size else ""),
                idx == st.quality_index % len(st.quality_options())))
        q_line.append("   (←→)", style=term.MUTED)
        f_line = Text(("الفورمات: " if ar else "Format: "))
        for idx, c in enumerate(CONTAINERS):
            f_line.append("  ")
            f_line.append_text(chip(c, idx == st.container_index % len(CONTAINERS)))
        f_line.append("   (f)", style=term.MUTED)
    else:
        q_line = Text(("الفورمات: " if ar else "Format: "))
        for idx, c in enumerate(AUDIO_FORMATS):
            q_line.append("  ")
            q_line.append_text(chip(c, idx == st.audio_index % len(AUDIO_FORMATS)))
        q_line.append("   (←→/f)", style=term.MUTED)
        est = st.est_audio_bytes()
        f_line = Text(("البت ريت: " if ar else "Bitrate:"))
        for idx, b in enumerate(BITRATES):
            f_line.append("  ")
            f_line.append_text(chip(b + " kbps",
                                    idx == st.bitrate_index % len(BITRATES)))
        if est:
            f_line.append(("   ≈ %s" % term.fmt_b(est)), style=term.MUTED)
        f_line.append("   (b)", style=term.MUTED)

    folder_line = Text(("المجلد: " if ar else "Folder: "))
    folder_line.append(st.folder or "~/Downloads/Tuneget",
                       style="bold " + term.ACCENT2)
    folder_line.append("   (o " + ("للتغيير" if ar else "to change") + ")",
                       style=term.MUTED)
    extra = Text("chapters %s · metadata/cover %s · subs %s · schedule %s · "
                 "speed %s" % ("on" if o["chapters"] else "off",
                               "on" if o["embed"] else "off",
                               o["subs"] or "off", o["at"] or "now",
                               ("%d KB/s" % o["limit"]) if o["limit"] else "full"),
                 style=term.MUTED)
    approve = Text()
    approve.append(("✓ Enter = موافقة وتنزيل %d" if ar else
                    "✓ Enter = approve & download %d") % chosen,
                   style="bold green3")
    approve.append(("   ·   مختار %d من %d" if ar else
                    "   ·   %d of %d selected") % (chosen, n),
                   style=term.MUTED)
    keys = Text(("Space اختيار · A الكل/لا شيء · R نطاق (1-5,8) · ↑↓ تنقّل · "
                 "c فصول · e بيانات · u ترجمة · t جدولة · x سرعة · a عربي · q إلغاء"
                 if ar else
                 "Space pick · A all/none · R range (1-5,8) · ↑↓ move · "
                 "c chapters · e metadata · u subs · t schedule · x speed · "
                 "a عربي · q cancel"), style=term.MUTED)
    parts = [head, tb, mode_line, q_line, f_line, folder_line, extra,
             approve, keys]
    if st.message:
        parts.append(Text(st.message, style=term.WARN))
    return Panel(Group(*parts), border_style=term.ACCENT, padding=(1, 2),
                 title="♪ " + ("اختر قبل التنزيل" if ar else "Choose, then download"))


# ------------------------------------------------------------------- runner
def _read_key():
    """One keypress, arrows normalised. POSIX + Windows, no dependencies."""
    if sys.platform == "win32":
        import msvcrt
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return {"H": "up", "P": "down", "K": "left", "M": "right"}.get(
                msvcrt.getwch(), "")
        return ch
    import termios, tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            seq = sys.stdin.read(2)
            return {"[A": "up", "[B": "down", "[C": "right",
                    "[D": "left"}.get(seq, "esc")
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def run_tui(engine, lang="en", read_key=None, ask=None, console=None):
    """Interactive loop. Returns 0. Caller guarantees a TTY."""
    st = State(lang=term.lang_of(lang))
    con = console or term.make_console()
    read_key = read_key or _read_key
    ask = ask or (lambda prompt: input(prompt))
    while st.running:
        con.clear()
        con.print(render(st, engine))
        action = handle_key(st, read_key())
        if not action or action == "quit":
            continue
        st.message = ""
        try:
            _do_action(st, engine, action, ask, con)
        except (EOFError, KeyboardInterrupt):
            st.screen, st.message = "dashboard", ""
        except Exception as e:                      # never crash the TUI
            st.message = "✗ %s\n→ %s" % (e, term.hint_for(e))
            st.screen = "dashboard"
    con.print("♪ Tuneget — bye / مع السلامة")
    return 0


def _do_action(st, engine, action, ask, con):
    if action in ("download", "preview"):
        raw = ask("Paste link(s): ").strip()
        urls = engine.split_links(raw)
        if not urls:
            st.message = "No link found — paste a YouTube or Spotify URL."
            return
        st.urls = urls
        items = engine.preview(urls)
        st.items = _picker_rows(items)
        _picker_meta(st, items, engine)
        st.selected = set(range(len(st.items)))
        st.explicit_selection = True
        st.cursor = 0
        st.screen = "preview" if action == "preview" else "picker"
    elif action == "paste":
        urls = engine.clipboard_urls()
        if not urls:
            st.message = ("No link on the clipboard. Copy a YouTube/Spotify "
                          "link first, then press v.")
            return
        st.urls = urls
        items = engine.preview(urls)
        st.items = _picker_rows(items)
        _picker_meta(st, items, engine)
        st.selected = set(range(len(st.items)))
        st.explicit_selection = True
        st.cursor, st.screen = 0, "picker"
    elif action == "search":
        words = ask("Search YouTube: ").strip()
        if words:
            st.items = engine.search(words, 12)
            st.cursor, st.screen = 0, "search"
    elif action == "library":
        st.items = engine.history(30)
    elif action == "doctor":
        st.diag = engine.diagnostics()
    elif action == "retry":
        st.jobs = engine.retry()
        st.screen = "queue"
        if not st.jobs:
            st.message = "Nothing to retry — library complete, queue empty."
            st.screen = "dashboard"
    elif action == "range-prompt":
        raw = ask("Select items (all, none, 1-5,8,10-12): ")
        sel = parse_selection(raw, len(st.items))
        if sel is None:
            st.message = "Could not read %r — try 1-5,8 or all." % raw.strip()
        else:
            st.selected, st.explicit_selection, st.message = sel, True, ""
    elif action == "folder-prompt":
        raw = ask("Output folder [%s]: " % (st.folder or "~/Downloads/Tuneget"))
        if raw.strip():
            st.folder = raw.strip()
    elif action == "confirm-download":
        urls = st.chosen_urls()
        st.jobs = engine.download(urls, st.download_opts(),
                                  progress=lambda jobs: _show_queue(con, st, jobs))
        st.screen = "queue"
        done = sum(j.get("state") == "done" for j in st.jobs)
        st.message = "✓ %d/%d %s" % (done, len(st.jobs),
                                     term.t(st.lang, "finished"))


def _picker_meta(st, preview_items, engine=None):
    """Header/folder/formats for the picker from preview/analyze rows."""
    first = next((x for x in preview_items if not x.get("error")), {})
    st.title = first.get("title") or ""
    st.kind = first.get("kind") or ""
    st.uploader = first.get("uploader") or ""
    st.formats = first.get("formats") or []
    if not st.folder:
        st.folder = getattr(engine, "default_dir", lambda: "")() or ""


def _picker_rows(preview_items):
    """Flatten preview results into pickable rows (playlist entries win)."""
    rows = []
    for x in preview_items:
        entries = x.get("items") or []
        if len(entries) > 1:
            rows.extend(entries)
        elif not x.get("error"):
            rows.append({"title": x.get("title"), "url": x.get("url"),
                         "duration": x.get("duration")})
    return rows


def _show_queue(con, st, jobs):
    st.jobs = jobs
    con.clear()
    con.print(term.queue_table(jobs, st.lang))
    time.sleep(0.05)
