import os, re, shutil, subprocess, threading, time, queue, itertools
import json, datetime
from . import deps, spotify
from .store import Store, data_dir

# yt-dlp is NOT bundled (1.7.0). It is loaded lazily from the newest
# existing copy -- user-managed or the user's own system package -- so
# Tuneget starts, and Spotify/local features work, even before yt-dlp
# is installed. A current existing copy is never downloaded again.
class _LazyYtDlp:
    _mod = None

    def _load(self):
        if self._mod is None:
            deps.activate_external_yt_dlp()
            try:
                import yt_dlp
            except Exception:
                raise deps.MissingDep(
                    "yt-dlp",
                    "YouTube needs yt-dlp, which Tuneget does not "
                    "bundle (to stay small) and which is not installed "
                    "yet. Install it for your user (~3 MB from PyPI, "
                    "no admin) from Settings > Dependencies or "
                    "`tg deps install`.")
            self._mod = yt_dlp
        return self._mod

    def __getattr__(self, name):
        return getattr(self._load(), name)


yt_dlp = _LazyYtDlp()


def yt_dlp_version():
    eff = deps.effective_yt_dlp()
    return eff["version"]

VIDEO_QUALITIES = ["best", "2160", "1440", "1080", "720", "480", "360", "240"]
AUDIO_FORMATS = ["mp3", "m4a", "opus", "best"]
AUDIO_BITRATES = ["320", "256", "192", "128"]


def _ffmpeg_candidates():
    """ffmpeg locations in priority order (env, user-picked, user-managed
    install, PATH, known locations). ffmpeg is NOT bundled in the package."""
    return [path for path, _source in deps.ffmpeg_candidates()]


def _ffmpeg_runnable(path):
    """True only if ffmpeg actually runs (-version), not just exists."""
    return deps.probe_binary(path, "ffmpeg") is not None


def _resolve_ffmpeg():
    r = deps.resolve_ffmpeg()
    return r["path"] if r else None


FFMPEG_PATH = FFMPEG_LOCATION = FFPROBE_PATH = None
FFMPEG_VERSION = FFMPEG_SOURCE = None
HAS_FFMPEG = False
_ffmpeg_checked_at = 0.0


def refresh_ffmpeg(force=False):
    """Re-resolve ffmpeg (e.g. right after the user installs it, without
    restarting Tuneget). Cached for a few seconds."""
    global FFMPEG_PATH, FFMPEG_LOCATION, FFPROBE_PATH
    global FFMPEG_VERSION, FFMPEG_SOURCE, HAS_FFMPEG, _ffmpeg_checked_at
    now = time.time()
    if not force and HAS_FFMPEG and now - _ffmpeg_checked_at < 30:
        return HAS_FFMPEG
    _ffmpeg_checked_at = now
    r = deps.resolve_ffmpeg()
    FFMPEG_PATH = r["path"] if r else None
    FFMPEG_LOCATION = r["dir"] if r else None
    FFPROBE_PATH = r["ffprobe"] if r else None
    FFMPEG_VERSION = r["version"] if r else None
    FFMPEG_SOURCE = r["source"] if r else None
    HAS_FFMPEG = r is not None
    return HAS_FFMPEG


refresh_ffmpeg(force=True)
SETTINGS = {"cookies_file": None, "cookies_browser": None, "ratelimit": None, "embed": True, "chapters": True, "skip_known": True, "proxy": None, "spotify_outdir": None}  # spotify_outdir: persisted Spotify base folder
def _settings_path():
    return os.path.join(data_dir(), "settings.json")
def load_settings():
    try:
        with open(_settings_path(), encoding="utf-8") as f:
            SETTINGS.update({k: v for k, v in json.load(f).items() if k in SETTINGS})
    except Exception:
        pass
def save_settings():
    try:
        with open(_settings_path(), "w", encoding="utf-8") as f:
            json.dump(SETTINGS, f, ensure_ascii=False)
    except Exception:
        pass
load_settings()


def default_dir():
    d = os.path.join(os.path.expanduser("~"), "Downloads", "Tuneget")
    os.makedirs(d, exist_ok=True)
    return d


def get_spotify_base_dir():
    """The persisted Spotify base folder (chosen first in the Spotify
    tab, changeable any time). Defaults under the Tuneget folder."""
    saved = SETTINGS.get("spotify_outdir")
    d = os.path.abspath(os.path.expanduser(saved)) if saved else \
        os.path.join(default_dir(), "Spotify")
    os.makedirs(d, exist_ok=True)
    return d


def set_spotify_base_dir(path):
    """Persist the Spotify base folder; survives restarts (settings.json)."""
    if not path or not str(path).strip():
        raise ValueError("Choose a base folder for Spotify downloads")
    d = os.path.abspath(os.path.expanduser(str(path).strip()))
    os.makedirs(d, exist_ok=True)
    SETTINGS["spotify_outdir"] = d
    save_settings()
    return d


class _Quiet:
    """Keep yt-dlp's own console noise out of the terminal; errors are reported by Tuneget."""
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass
    def error(self, m): pass


def _base_opts():
    refresh_ffmpeg()
    o = {"logger": _Quiet(), "quiet": True, "no_warnings": True, "noprogress": True, "retries": 5,
         "fragment_retries": 5, "ignoreerrors": False, "nocheckcertificate": False}
    if HAS_FFMPEG and FFMPEG_LOCATION:
        o["ffmpeg_location"] = FFMPEG_LOCATION
    if shutil.which("node"):
        o["js_runtimes"] = {"node": {}}
    if SETTINGS["cookies_file"]:
        o["cookiefile"] = SETTINGS["cookies_file"]
    if SETTINGS["cookies_browser"]:
        o["cookiesfrombrowser"] = (SETTINGS["cookies_browser"],)
    if SETTINGS.get("proxy"):
        o["proxy"] = SETTINGS["proxy"]
    return o


def thumb_of(info, size="hqdefault"):
    """Best thumbnail URL for a video/playlist entry, with a YouTube-id fallback.

    Preview bug fix: flat playlist entries often carry no thumbnail fields at
    all, so derive i.ytimg.com/vi/<id>/... from the 11-char video id. That is
    what makes every playlist row show a real thumbnail like YouTube."""
    if not info:
        return None
    th = info.get("thumbnail")
    if th:
        return th
    thumbs = [t for t in (info.get("thumbnails") or []) if t and t.get("url")]
    if thumbs:
        return thumbs[-1]["url"]
    vid = str(info.get("id") or "")
    if len(vid) == 11 and re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        return "https://i.ytimg.com/vi/%s/%s.jpg" % (vid, size)
    return None


def entry_view(e, i=None):
    vid = str(e.get("id") or "")
    url = e.get("url") or e.get("webpage_url") or ""
    if not url.startswith("http") and len(vid) == 11:
        url = "https://www.youtube.com/watch?v=" + vid
    return {"index": i, "id": vid or None, "url": url, "title": e.get("title") or vid,
            "duration": e.get("duration"), "channel": e.get("channel") or e.get("uploader"),
            "thumb": thumb_of(e, "mqdefault"), "thumbnail": thumb_of(e, "mqdefault")}


def size_label(n):
    if not n:
        return "size unknown"
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.1f} {u}"
        n /= 1024


def split_links(text):
    """Links separated by spaces, commas or new lines."""
    import re as _re
    out = []
    for u in _re.split(r"[\s,]+", text or ""):
        if u and _re.fullmatch(r"[A-Za-z0-9_-]{11}", u) and not u.startswith("-"):
            u = "https://www.youtube.com/watch?v=" + u  # bare YouTube video id
        if u:
            out.append(u)
    return out


def preview(urls):
    """Look at several links at once (in parallel). One row per link: title, kind, item count, chapters."""
    from concurrent.futures import ThreadPoolExecutor
    def one(u):
        try:
            r = analyze(u)
            return {"url": u, "kind": r["kind"], "title": r["title"], "count": r["count"],
                    "duration": r.get("duration"), "chapters": r.get("chapters", []),
                    "entries": [e.get("title") for e in r.get("entries", [])][:5],
                    "items": r.get("entries", [])[:500], "thumbnail": r.get("thumbnail"), "uploader": r.get("uploader"),
                    "spotify_kind": r.get("spotify_kind"),
                    "folder_name": r.get("folder_name")}
        except Exception as e:
            return {"url": u, "error": str(e).replace("ERROR: ", "")[:300]}
    with ThreadPoolExecutor(max_workers=4) as ex:
        return list(ex.map(one, urls))


def analyze(url):
    """Look at a link without downloading: title, formats (res/fps/codec/size), chapters, subtitle languages."""
    if spotify.is_spotify(url):
        try:
            f = spotify.preview_fast(url)
        except Exception:
            f = None
        if f and f["entries"]:
            return {"kind": "spotify", "spotify_kind": f.get("kind"),
                    "title": f["name"], "count": len(f["entries"]), "formats": [],
                    "thumbnail": f.get("thumbnail"),
                    "folder_name": sanitize_folder_name(f["name"]),
                    "duration": sum(e["duration"] or 0 for e in f["entries"]) or None,
                    "entries": f["entries"][:500], "chapters": [], "subtitles": []}
        i = spotify.read(url)
        return {"kind": "spotify", "spotify_kind": i.get("kind"),
                "title": i["name"], "count": len(i["songs"]), "formats": [],
                "folder_name": sanitize_folder_name(i["name"]),
                "entries": [{"index": n, "title": f"{t.artist} - {t.name}",
                             "duration": getattr(t, "duration", None),
                             "thumb": getattr(t, "cover_url", None),
                             "url": getattr(t, "url", None)} for n, t in enumerate(i["songs"], 1)][:200],
                "chapters": [], "subtitles": []}
    o = _base_opts()
    o.update(extract_flat="in_playlist", skip_download=True)
    with yt_dlp.YoutubeDL(o) as y:
        info = y.extract_info(url, download=False)
    if info.get("_type") == "playlist" or info.get("entries") is not None:
        es = [e for e in info["entries"] if e]
        th = thumb_of(info) or (thumb_of(es[0]) if es else None)
        return {"kind": "playlist", "title": info.get("title") or "Playlist", "count": len(es), "formats": [],
                "thumbnail": th, "uploader": info.get("uploader") or info.get("channel"),
                "entries": [entry_view(e, i) for i, e in enumerate(es, 1)][:500],
                "chapters": [], "subtitles": []}
    o.pop("extract_flat")
    with yt_dlp.YoutubeDL(o) as y:
        info = y.extract_info(url, download=False)
    fm = []
    for f in info.get("formats", []):
        if not f.get("format_id") or (f.get("vcodec") in (None, "none")):
            continue
        sz = f.get("filesize") or f.get("filesize_approx")
        fm.append({"id": str(f["format_id"]), "height": f.get("height"), "fps": f.get("fps"),
                   "vcodec": (f.get("vcodec") or "").split(".")[0], "acodec": (f.get("acodec") or "none").split(".")[0],
                   "size": sz, "label": f'{f.get("height")}p' + (f' {f["fps"]:g}fps' if f.get("fps") else "") +
                   f' · {(f.get("vcodec") or "").split(".")[0]} · {size_label(sz)}'})
    fm.sort(key=lambda f: (f["height"] or 0, f["fps"] or 0))
    subs = sorted(set(list((info.get("subtitles") or {}).keys()) + list((info.get("automatic_captions") or {}).keys())))
    return {"kind": "video", "id": info.get("id"), "url": info.get("webpage_url") or url, "title": info.get("title"), "duration": info.get("duration"), "count": 1,
            "uploader": info.get("uploader"), "thumbnail": thumb_of(info), "formats": fm, "entries": [],
            "chapters": [{"title": c.get("title"), "start": c.get("start_time"), "end": c.get("end_time")}
                         for c in info.get("chapters") or []], "subtitles": subs[:60]}


def parse_import_list(text):
    res, urls = [], []
    for n, raw in enumerate(text.splitlines(), 1):
        v = raw.strip()
        if not v or v.startswith("#"):
            continue
        if v.startswith(("http://", "https://")):
            urls.append(v)
            res.append({"line": n, "url": v, "status": "queued"})
        else:
            res.append({"line": n, "status": "invalid", "message": "Expected an http:// or https:// link"})
    return urls, res


def diagnostics():
    refresh_ffmpeg(force=True)
    sp = deps.resolve_spotdl()
    spotdl_v = sp["version"] if sp and sp.get("working") else None
    d = {"yt_dlp": yt_dlp_version(),
         "yt_dlp_source": deps.effective_yt_dlp()["source"],
         "ffmpeg": HAS_FFMPEG, "ffmpeg_path": FFMPEG_PATH,
         "ffmpeg_version": FFMPEG_VERSION, "ffmpeg_source": FFMPEG_SOURCE,
         "ffprobe_path": FFPROBE_PATH, "ffprobe_optional": True,
         "node": bool(shutil.which("node")),
         "nvenc": False, "vaapi": False, "spotdl": spotdl_v}
    if d["ffmpeg"]:
        try:
            t = subprocess.run([FFMPEG_PATH, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=10).stdout.lower()
            d["nvenc"] = "nvenc" in t and bool(shutil.which("nvidia-smi"))
            d["vaapi"] = "vaapi" in t and os.path.exists("/dev/dri")
        except Exception:
            pass
    d["deps"] = deps.status()
    return d


def refresh_media_server(kind):
    """Ask Jellyfin/Plex to rescan. Env: JELLYFIN_URL + JELLYFIN_TOKEN, or PLEX_URL + PLEX_TOKEN."""
    import urllib.request
    kind = kind.lower()
    base = os.environ.get(kind.upper() + "_URL", "").rstrip("/")
    tok = os.environ.get(kind.upper() + "_TOKEN", "")
    if kind not in ("jellyfin", "plex"):
        raise ValueError("Unsupported media server")
    if not base or not tok:
        raise ValueError(f"Set {kind.upper()}_URL and {kind.upper()}_TOKEN")
    if kind == "jellyfin":
        req = urllib.request.Request(base + "/Library/Refresh", method="POST", headers={"X-Emby-Token": tok})
    else:
        req = urllib.request.Request(base + "/library/sections/all/refresh?X-Plex-Token=" + tok, method="GET")
    urllib.request.urlopen(req, timeout=15).read()
    return {"status": "refresh requested", "server": kind}


def clean(s):
    return re.sub(r'[\\/:*?"<>|]+', "_", s or "").strip(" .")[:120] or "untitled"


_WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | \
    {"com%d" % i for i in range(1, 10)} | {"lpt%d" % i for i in range(1, 10)}


def sanitize_folder_name(name, fallback="Spotify playlist"):
    """One safe folder name from a playlist title or a user edit.

    Never a path: separators and traversal ("../../etc", "a/b", "C:\\x")
    are flattened, control/illegal characters become "_", leading dots
    and trailing dots/spaces (Windows) are stripped, reserved device
    names get a suffix, and the result is length-capped. Empty input
    falls back (the playlist name, or a generic label)."""
    s = re.sub(r"[\x00-\x1f\x7f]", " ", str(name or ""))
    s = re.sub(r'[\\/:*?"<>|]+', "_", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    s = s.lstrip(".").strip(" .")[:100].strip(" .")
    if not s or s in (".", ".."):
        s = re.sub(r'[\\/:*?"<>|]+', "_", str(fallback or "")).strip(" .")[:100] \
            or "Spotify playlist"
    if s.split(".")[0].casefold() in _WINDOWS_RESERVED:
        s += "_"
    return s


def dedupe_folder_name(name, used):
    """`name`, or `name (2)`, `name (3)`... if already in `used`
    (case-insensitive, so Windows/macOS filesystems stay distinct)."""
    name = sanitize_folder_name(name)
    if name.casefold() not in used:
        return name
    for n in range(2, 1000):
        cand = "%s (%d)" % (name[:94].rstrip(" ."), n)
        if cand.casefold() not in used:
            return cand
    return name + " (1000)"


def dedupe_folder_names(names):
    used, out = set(), []
    for n in names:
        d = dedupe_folder_name(n, used)
        used.add(d.casefold())
        out.append(d)
    return out


class Job:
    _ids = itertools.count(1)

    def __init__(self, url, title, mode, quality, afmt, bitrate, outdir, group=None, meta=None, opts=None):
        self.id = next(Job._ids)
        self.url, self.title, self.group = url, title, group
        self.mode, self.quality, self.afmt, self.bitrate = mode, quality, afmt, bitrate
        self.outdir, self.meta = outdir, meta
        self.state, self.pct, self.speed, self.eta = "queued", 0.0, 0, None
        self.started = self.finished = None
        self.size, self.error, self.file = 0, "", ""
        self.warning = ""
        self.cancel = False
        self.paused = False
        self.opts = opts or {}  # format_id, subs, split_chapters, ratelimit_kbps, run_at

    def view(self):
        el = None
        if self.started:
            el = int((self.finished or time.time()) - self.started)
        return {"id": self.id, "title": self.title, "group": self.group, "state": self.state,
                "pct": round(self.pct, 1), "speed": self.speed, "eta": self.eta,
                "elapsed": el, "size": self.size, "error": self.error, "file": self.file,
                "mode": self.mode, "quality": self.quality, "afmt": self.afmt, "outdir": self.outdir,
                "spotify": self.url == "spotdl",
                "folder": os.path.basename(self.outdir.rstrip("/\\")) if self.url == "spotdl" else None,
                "pending_folder": self.opts.get("pending_folder"),
                "run_at": self.opts.get("run_at"), "format_id": self.opts.get("format_id"),
                "warning": self.warning,
                "thumb": (self.meta.get("cover_url") or self.meta.get("thumbnail")
                          or self.meta.get("thumb")) if isinstance(self.meta, dict) else None}


class Cancelled(Exception):
    pass


class Paused(Exception):
    pass


class Manager:
    def __init__(self, workers=3, store=None):
        self.store = store if store is not None else Store()
        self.jobs, self.lock, self.q = [], threading.Lock(), queue.Queue()
        # Folder renames requested while a track is being written are
        # held here and applied between tracks (see rename_group_folder).
        self._folder_lock = threading.Lock()
        self._pending_renames = {}  # outdir -> {folder, target, group}
        self.ws = [threading.Thread(target=self._work, daemon=True) for _ in range(workers)]
        for w in self.ws:
            w.start()
        threading.Thread(target=self._scheduler, daemon=True).start()
        # Auto-update managed deps (only after first consent, <=1x/day,
        # never while a download is running). Silent on failure.
        deps.maybe_auto_update_async(
            busy=lambda: any(j.state in ("downloading", "processing")
                             for j in self.jobs))
        for spec in self.store.load_queue():  # restore unfinished queue from last session
            # A job that finished just before the app closed can still be
            # in the saved queue; never download it again (unless the
            # user explicitly asked with --again / force).
            if not (spec.get("opts") or {}).get("force") and \
                    self.store.in_history(spec["url"], spec["mode"]):
                continue
            j = Job(spec["url"], spec["title"], spec["mode"], spec["quality"], spec["afmt"], spec["bitrate"],
                    spec["outdir"], group=spec.get("group"), opts=spec.get("opts"))
            if spec["url"] != "spotdl":
                self._enqueue(j)

    # ---- queue bookkeeping
    def _enqueue(self, j):
        with self.lock:
            self.jobs.append(j)
        if j.opts.get("run_at") and j.opts["run_at"] > time.time():
            j.state = "scheduled"
        else:
            self.q.put(j)
        self._persist()

    def _persist(self, exclude_id=None):
        with self.lock:
            specs = [(j.id, {"url": j.url, "title": j.title, "mode": j.mode, "quality": j.quality, "afmt": j.afmt,
                             "bitrate": j.bitrate, "outdir": j.outdir, "group": j.group, "opts": j.opts})
                     for j in self.jobs if j.id != exclude_id
                     and j.state in ("queued", "scheduled", "paused", "downloading") and j.url != "spotdl"]
        self.store.save_queue(specs)

    def _scheduler(self):
        while True:
            time.sleep(1)
            now = time.time()
            with self.lock:
                due = [j for j in self.jobs if j.state == "scheduled" and j.opts.get("run_at", 0) <= now]
            for j in due:
                j.state = "queued"
                self.q.put(j)

    # ---- expanding links into jobs
    def add(self, urls, mode="video", quality="best", afmt="mp3", bitrate="192", outdir=None, **opts):
        """opts: format_id, subs (list of lang), split_chapters (bool),
        ratelimit_kbps, run_at (unix time). Spotify organization:
        spotify_items=[{url, folder|folder_name}] and/or folder_name /
        folder_names (dict by url, or list parallel to urls) choose each
        playlist's subfolder under `outdir` (the base folder); names are
        sanitized and de-duplicated within the batch with " (2)" etc."""
        outdir = outdir or default_dir()
        os.makedirs(outdir, exist_ok=True)
        entries = []  # (url, folder_name|None)
        seen_urls = set()
        for item in opts.pop("spotify_items", None) or []:
            if isinstance(item, dict) and str(item.get("url") or "").strip():
                u = str(item["url"]).strip()
                entries.append((u, item.get("folder_name", item.get("folder"))))
                seen_urls.add(u)
        folder_names = opts.pop("folder_names", None)
        single_folder = opts.pop("folder_name", None)
        url_list = [u.strip() for u in (urls or []) if u and u.strip()]
        for i, u in enumerate(url_list):
            if u in seen_urls:
                continue
            folder = single_folder
            if isinstance(folder_names, dict):
                folder = folder_names.get(u, folder)
            elif isinstance(folder_names, (list, tuple)) and i < len(folder_names):
                folder = folder_names[i]
            entries.append((u, folder))
            seen_urls.add(u)
        added, errors, skipped, playlists = [], [], [], []
        used_folders = set()  # within this batch, per base folder
        for url, folder_name in entries:
            try:
                if SETTINGS["skip_known"] and not opts.get("force") and self.store.in_history(url, mode):
                    skipped.append(url)
                    continue
                jobs = self._expand(url, mode, quality, afmt, bitrate, outdir, opts,
                                    folder_name=folder_name)
                self._dedupe_spotify_folder(jobs, used_folders)
                for j in jobs:
                    self._enqueue(j)
                    added.append(j.id)
                if jobs and jobs[0].url == "spotdl":
                    playlists.append({"url": url, "tracks": len(jobs),
                                      "folder": os.path.basename(jobs[0].outdir),
                                      "outdir": jobs[0].outdir,
                                      "group": jobs[0].group})
            except Exception as e:
                errors.append({"url": url, "error": re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")[:300]})
        return {"added": added, "errors": errors, "skipped": skipped,
                "playlists": playlists}

    @staticmethod
    def _dedupe_spotify_folder(jobs, used):
        """Two playlists in one batch never share a folder: the second
        "Chill" becomes "Chill (2)" (jobs + group updated together)."""
        if not jobs or jobs[0].url != "spotdl" or not jobs[0].group:
            return
        base = os.path.dirname(jobs[0].outdir)
        name = os.path.basename(jobs[0].outdir)
        final = dedupe_folder_name(name, used)
        used.add(final.casefold())
        if final != name:
            for j in jobs:
                j.outdir = os.path.join(base, final)
                j.group = "Spotify: " + final

    def _expand(self, url, mode, quality, afmt, bitrate, outdir, opts, folder_name=None):
        if spotify.is_spotify(url):
            info = spotify.read(url, afmt, bitrate)
            multi = info["kind"] != "track"
            # Automatic organization: every playlist/album/artist gets
            # its own subfolder under the chosen base folder, named
            # after it unless the user edited the name before download.
            if folder_name is not None and str(folder_name).strip():
                folder = sanitize_folder_name(folder_name, fallback=info["name"])
            elif multi:
                folder = sanitize_folder_name(info["name"])
            else:
                folder = None
            sub = os.path.join(outdir, folder) if folder else outdir
            if folder and os.path.commonpath([os.path.abspath(outdir),
                                               os.path.abspath(sub)]) != os.path.abspath(outdir):
                raise RuntimeError("Invalid folder name")
            out = [Job("spotdl", f"{t.artist} - {t.name}", "audio", quality, afmt, bitrate, sub,
                       group=("Spotify: " + folder) if folder else None, meta=t, opts=dict(opts)) for t in info["songs"]]
            if not out:
                raise RuntimeError("No tracks found (private or unavailable Spotify link)")
            return out
        o = _base_opts()
        o.update(extract_flat="in_playlist", skip_download=True)
        with yt_dlp.YoutubeDL(o) as y:
            info = y.extract_info(url, download=False)
        if info.get("_type") == "playlist" or info.get("entries") is not None:
            name = info.get("title") or "Playlist"
            sub = os.path.join(outdir, clean(name))
            out = []
            for i, e in enumerate([e for e in info["entries"] if e], 1):
                u = e.get("url") or e.get("webpage_url") or ""
                if not u.startswith("http"):
                    u = "https://www.youtube.com/watch?v=" + e["id"]
                out.append(Job(u, f'{i:02d}. {e.get("title") or e["id"]}', mode, quality, afmt, bitrate, sub,
                               group="Playlist: " + name, meta={"thumb": best_thumbnail(e)},
                    opts=opts))
            if not out:
                raise RuntimeError("Playlist is empty or private")
            return out
        return [Job(info.get("webpage_url") or url, info.get("title") or url, mode, quality, afmt, bitrate, outdir,
                    meta={"thumb": best_thumbnail(info)}, opts=opts)]

    # ---- renaming a playlist folder, even while it downloads
    def rename_group_folder(self, new_name, group=None, outdir=None):
        """Rename a Spotify playlist's folder at any time.

        Safe approach: if no track of the group is being written, the
        folder is renamed on disk immediately and every job (done,
        queued, paused) is pointed at the new path. If a track IS
        downloading/processing, the rename is queued as pending and
        applied the moment that track finishes, before the next queued
        track starts -- the worker writes through a path template, so
        renaming under it could split the playlist across two folders
        or fail on Windows file locks. No file is ever overwritten:
        a colliding target gets a " (2)" suffix, reported back."""
        with self._folder_lock:
            jobs = [j for j in self.jobs if j.url == "spotdl" and j.group
                    and (outdir is None or j.outdir == outdir)
                    and (group is None or j.group == group)]
            if not jobs:
                raise ValueError("Playlist not found in the queue")
            current = jobs[0].outdir
            base = os.path.dirname(current)
            folder = sanitize_folder_name(new_name,
                                          fallback=os.path.basename(current))
            if folder.casefold() == os.path.basename(current).casefold():
                return {"ok": True, "pending": False, "folder": folder,
                        "outdir": current, "group": jobs[0].group}
            taken = {os.path.basename(p).casefold() for p in
                     (os.listdir(base) if os.path.isdir(base) else [])}
            taken.discard(os.path.basename(current).casefold())
            # A target that is an existing empty folder may be reused;
            # anything with content (or a file) is never merged into.
            target = os.path.join(base, folder)
            if os.path.lexists(target) and not (
                    os.path.isdir(target) and not os.listdir(target)):
                folder = dedupe_folder_name(folder, taken)
                target = os.path.join(base, folder)
            active = any(j.state in ("downloading", "processing")
                         for j in jobs)
            if active:
                self._pending_renames[current] = {
                    "folder": folder, "target": target,
                    "group": jobs[0].group}
                for j in jobs:
                    j.opts["pending_folder"] = folder
                    j.opts["pending_outdir"] = target
                return {"ok": True, "pending": True, "folder": folder,
                        "outdir": target, "group": jobs[0].group,
                        "message": "Renames to \"%s\" as soon as the "
                                   "current track finishes." % folder}
            return self._apply_rename_locked(jobs, current, folder, target)

    def _apply_rename_locked(self, jobs, current, folder, target, schedule_retry=True):
        """Rename on disk + repoint jobs. Caller holds _folder_lock and
        has checked no track of the group is being written."""
        base = os.path.dirname(current)
        # Re-check collisions at apply time (the target may have been
        # created while a pending rename waited).
        if os.path.lexists(target) and os.path.abspath(target) != \
                os.path.abspath(current) and not (
                os.path.isdir(target) and not os.listdir(target)):
            taken = {n.casefold() for n in
                     (os.listdir(base) if os.path.isdir(base) else [])}
            taken.discard(os.path.basename(current).casefold())
            folder = dedupe_folder_name(folder, taken)
            target = os.path.join(base, folder)
        try:
            if os.path.isdir(current):
                if os.path.isdir(target) and not os.listdir(target):
                    os.rmdir(target)
                os.rename(current, target)
            else:
                os.makedirs(target, exist_ok=True)
        except OSError as e:
            # Locked (e.g. Windows): keep it pending and retry in the
            # background instead of losing the user's rename.
            self._pending_renames[current] = {
                "folder": folder, "target": target, "group": jobs[0].group}
            for j in jobs:
                j.opts["pending_folder"] = folder
                j.opts["pending_outdir"] = target
            if schedule_retry:
                self._schedule_rename_retry(current)
            return {"ok": True, "pending": True, "folder": folder,
                    "outdir": target, "group": jobs[0].group,
                    "message": "Folder is in use (%s); the rename will "
                               "apply automatically." % e}
        self._pending_renames.pop(current, None)
        new_group = "Spotify: " + folder
        for j in jobs:
            if j.file and os.path.abspath(os.path.dirname(j.file)) == \
                    os.path.abspath(current):
                j.file = os.path.join(target, os.path.basename(j.file))
            j.outdir = target
            j.group = new_group
            j.opts.pop("pending_folder", None)
            j.opts.pop("pending_outdir", None)
        self._persist()
        return {"ok": True, "pending": False, "folder": folder,
                "outdir": target, "group": new_group}

    def _maybe_apply_pending(self, group, exclude_id=None):
        """Apply a pending rename once no track of the group is active
        (called when a track finishes, and before a queued one starts)."""
        if not group:
            return
        with self._folder_lock:
            for current, pend in list(self._pending_renames.items()):
                if pend["group"] != group:
                    continue
                jobs = [j for j in self.jobs if j.url == "spotdl"
                        and j.outdir == current]
                if any(j.state in ("downloading", "processing")
                       and j.id != exclude_id for j in jobs):
                    return
                if jobs:
                    self._apply_rename_locked(jobs, current,
                                              pend["folder"], pend["target"])
                else:
                    self._pending_renames.pop(current, None)
                return

    def _schedule_rename_retry(self, current, attempts=30):
        def retry(left):
            time.sleep(2)
            with self._folder_lock:
                pend = self._pending_renames.get(current)
                if not pend:
                    return
                jobs = [j for j in self.jobs if j.url == "spotdl"
                        and j.outdir == current]
                if any(j.state in ("downloading", "processing")
                       for j in jobs):
                    pass  # the finisher applies it; keep waiting below
                elif jobs:
                    r = self._apply_rename_locked(
                        jobs, current, pend["folder"], pend["target"],
                        schedule_retry=False)
                    if not r.get("pending"):
                        return
                else:
                    self._pending_renames.pop(current, None)
                    return
            if left > 1:
                retry(left - 1)
        threading.Thread(target=retry, args=(attempts,), daemon=True,
                         name="folder-rename-retry").start()

    def _wait_for_pending_rename(self, j):
        """A queued Spotify track never starts into a folder that is
        about to be renamed: wait for the active track to finish and
        the rename to apply, then start into the new folder."""
        while j.group and not j.cancel:
            with self._folder_lock:
                pend = self._pending_renames.get(j.outdir)
                if not pend or pend["group"] != j.group:
                    return
                others_active = any(
                    x.state in ("downloading", "processing") and x.id != j.id
                    for x in self.jobs
                    if x.url == "spotdl" and x.outdir == j.outdir)
            if not others_active:
                self._maybe_apply_pending(j.group, exclude_id=j.id)
                return
            time.sleep(0.2)

    # ---- worker
    def _work(self):
        while True:
            j = self.q.get()
            if j.cancel or j.state in ("cancelled", "paused"):
                continue
            if j.url == "spotdl":
                self._wait_for_pending_rename(j)
                if j.cancel or j.state in ("cancelled", "paused"):
                    continue
            outcome = None
            try:
                self._run(j)
                outcome = "done"
            except Paused:
                outcome = "paused"
            except Cancelled:
                outcome = "cancelled"
            except Exception as e:
                j.error = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "")[:300]
                outcome = "error"
            j.finished = time.time()
            if j.url == "spotdl":
                # Between tracks: apply a rename requested while this
                # track was downloading, before history/queue persist
                # and before the next queued track starts.
                self._maybe_apply_pending(j.group, exclude_id=j.id)
            if outcome == "done":
                self.store.add_history(j.url if j.url != "spotdl" else f"spotify:{j.title}", j.title, j.file, j.mode, j.size)
            # Persist before the terminal state is visible: a one-shot
            # CLI exits as soon as it sees done/error, and must not
            # leave this job in the saved queue to run again next time.
            self._persist(exclude_id=None if outcome == "paused" else j.id)
            j.state = outcome
            if outcome == "done":
                self._media_refresh()

    def _media_refresh(self):
        for k in ("jellyfin", "plex"):
            if os.environ.get(k.upper() + "_URL") and not any(
                    x.state in ("queued", "downloading", "processing") for x in self.jobs):
                try:
                    refresh_media_server(k)
                except Exception:
                    pass

    def _opts(self, j):
        o = _base_opts()
        has_ffmpeg = HAS_FFMPEG
        if not has_ffmpeg:
            # Safe fallback, never abort: pre-merged format for video,
            # original audio instead of converted mp3/m4a/opus.
            if j.mode == "audio" and j.afmt != "best":
                j.warning = ("ffmpeg is not installed: saved the original "
                             "audio instead of %s. Install ffmpeg from "
                             "Settings > Dependencies or `tg deps install`."
                             % j.afmt)
            elif j.mode == "video":
                j.warning = ("ffmpeg is not installed: using a "
                             "pre-merged format (best quality needs ffmpeg "
                             "to merge video+audio). Install it from "
                             "Settings > Dependencies or `tg deps install`.")
        os.makedirs(j.outdir, exist_ok=True)
        tmpl = (j.opts.get("filename_template") or "%(title)s").strip() or "%(title)s"
        tmpl = tmpl.replace("\\", "_").replace("/", "_").strip(" .") or "%(title)s"  # template names the file, never a path
        if not tmpl.endswith(".%(ext)s"):
            tmpl += ".%(ext)s"
        o["outtmpl"] = os.path.join(j.outdir, tmpl)
        if j.opts.get("concurrent_fragments"):
            o["concurrent_fragment_downloads"] = max(1, min(16, int(j.opts["concurrent_fragments"])))
        if j.opts.get("proxy"):
            o["proxy"] = j.opts["proxy"]
        trim = j.opts.get("trim")  # "MM:SS-MM:SS" or "START-END" in seconds
        if trim:
            m = re.fullmatch(r"\s*([0-9:]+)\s*-\s*([0-9:]+)\s*", str(trim))
            if m:
                def _sec(x):
                    parts = [int(v) for v in x.split(":")]
                    t = 0
                    for v in parts:
                        t = t * 60 + v
                    return t
                o["download_ranges"] = lambda info, ydl, a=_sec(m.group(1)), b=_sec(m.group(2)): [{"start_time": a, "end_time": b}]
                o["force_keyframes_at_cuts"] = True
        o["noplaylist"] = True
        o["continuedl"] = True
        rl = j.opts.get("ratelimit_kbps") or SETTINGS["ratelimit"]
        if rl:
            o["ratelimit"] = int(rl) * 1024
        pps = []
        fid = j.opts.get("format_id")
        if j.mode == "audio":
            o["format"] = "bestaudio/best"
            if has_ffmpeg and j.afmt != "best":
                pp = {"key": "FFmpegExtractAudio", "preferredcodec": j.afmt}
                if j.afmt == "mp3":
                    pp["preferredquality"] = j.bitrate
                pps.append(pp)
        else:
            h = "" if j.quality == "best" else f"[height<={j.quality}]"
            if fid:
                o["format"] = f"{fid}+ba/{fid}/b" if has_ffmpeg else f"{fid}/b/bv*{h}"
            elif has_ffmpeg and (j.opts.get("container") or "mp4") == "mp4":
                # Prefer H.264 + AAC inside .mp4 so the file plays in
                # Windows Media Player / QuickTime too, not only VLC;
                # fall back to any codec when those are unavailable.
                o["format"] = (f"bv*{h}[vcodec^=avc1]+ba[ext=m4a]"
                               f"/bv*{h}+ba/b{h}/b")
            elif has_ffmpeg:
                o["format"] = f"bv*{h}+ba/b{h}/b"
            else:
                # No ffmpeg to merge, and many videos no longer offer a
                # pre-merged format at all: fall back to video-only
                # rather than failing with "format not available".
                o["format"] = f"b{h}/bv*{h}/b/bv*"
            if has_ffmpeg:
                o["merge_output_format"] = j.opts.get("container") or "mp4"
        if has_ffmpeg and SETTINGS["embed"]:
            pps.append({"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": bool(SETTINGS["chapters"])})  # chapters shown in players (VLC, mpv, YouTube-style bars)
            if j.mode == "audio" and j.afmt in ("mp3", "m4a", "opus"):
                o["writethumbnail"] = True
                pps.append({"key": "EmbedThumbnail"})
        subs = j.opts.get("subs")
        if subs:
            o.update(writesubtitles=True, writeautomaticsub=True, subtitleslangs=list(subs))
            if has_ffmpeg and j.mode == "video":
                pps.append({"key": "FFmpegEmbedSubtitle"})
        sb = j.opts.get("sponsorblock")  # "remove" | "mark"
        if sb in ("remove", "mark"):
            cats = j.opts.get("sponsorblock_categories") or ["sponsor", "selfpromo", "interaction"]
            pps.append({"key": "SponsorBlock", "categories": cats, "when": "after_filter"})
            pps.append({"key": "ModifyChapters", "remove_sponsor_segments": cats if sb == "remove" else [],
                        "sponsorblock_chapter_title": "[SponsorBlock]: %(category_names)l"})
        if j.opts.get("split_chapters") and has_ffmpeg:
            pps.append({"key": "FFmpegSplitChapters", "force_keyframes": False})
            base = o["outtmpl"][:-len(".%(ext)s")]
            o["outtmpl"] = {"default": o["outtmpl"],
                            "chapter": base + " - %(section_number)02d %(section_title)s.%(ext)s"}
        o["postprocessors"] = pps
        o["progress_hooks"] = [self._hook(j)]
        return o

    @staticmethod
    def _hook(j):
        def hook(d):
            if j.cancel:
                raise Cancelled()
            if j.paused:
                raise Paused()
            if d["status"] == "downloading":
                tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if tot:
                    j.pct = min(99.0, d.get("downloaded_bytes", 0) * 100.0 / tot)
                    j.size = tot
                j.speed, j.eta = d.get("speed") or 0, d.get("eta")
                j.state = "downloading"
            elif d["status"] == "finished":
                j.state, j.pct, j.eta = "processing", 99.0, 0
                j.file = d.get("filename", "")
        return hook

    def _run(self, j):
        j.started = j.started or time.time()
        j.state = "downloading"
        if j.url == "spotdl":
            j.hook = self._hook(j)
            j.file = spotify.download(j.meta, j, j.afmt if j.afmt != "best" else "mp3", j.bitrate, j.outdir)
            if os.path.exists(j.file):
                j.size = os.path.getsize(j.file)
            # Worker flips to "done" only after history + queue persist,
            # so a CLI exiting on "done" cannot resurrect this job.
            j.state, j.pct, j.eta = "processing", 100.0, 0
            return
        refresh_ffmpeg()
        opts = self._opts(j)
        try:
            self._download(j, opts)
        except (Cancelled, Paused):
            raise
        except Exception:
            # Browser cookies can force yt-dlp onto a client that some
            # videos reject (e.g. embed-restricted ones), so a download
            # that fails with cookies configured gets exactly one retry
            # without them. No cookies configured -> no retry.
            if "cookiefile" not in opts and "cookiesfrombrowser" not in opts:
                raise
            retry_opts = {k: v for k, v in opts.items()
                          if k not in ("cookiefile", "cookiesfrombrowser")}
            j.pct, j.speed, j.eta = 0.0, 0, None
            self._download(j, retry_opts)
        j.state, j.pct, j.eta = "processing", 100.0, 0

    def _download(self, j, opts):
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(j.url, download=True)
            if info and "entries" in info:
                info = info["entries"][0]
            if info:
                p = y.prepare_filename(info)
                if j.mode == "audio" and HAS_FFMPEG and j.afmt != "best":
                    p = os.path.splitext(p)[0] + "." + j.afmt
                elif j.mode == "video" and HAS_FFMPEG:
                    p = os.path.splitext(p)[0] + "." + (
                        j.opts.get("container") or "mp4")
                j.file = p
                if os.path.exists(p):
                    j.size = os.path.getsize(p)

    # ---- control
    def snapshot(self):
        with self.lock:
            return [j.view() for j in self.jobs]

    def _find(self, jid):
        return next((j for j in self.jobs if j.id == jid), None)

    def cancel(self, jid=None):
        with self.lock:
            for j in self.jobs:
                if (jid is None or j.id == jid) and j.state in ("queued", "scheduled", "paused", "downloading", "processing"):
                    j.cancel = True
                    if j.state != "downloading" and j.state != "processing":
                        j.state = "cancelled"
        self._persist()

    def pause(self, jid):
        j = self._find(jid)
        if j and j.url != "spotdl" and j.state in ("queued", "scheduled", "downloading"):
            j.paused = True
            if j.state in ("queued", "scheduled"):
                j.state = "paused"
        self._persist()

    def resume(self, jid):
        j = self._find(jid)
        if j and j.state == "paused":
            j.paused = False
            if j.opts.get("run_at") and j.opts["run_at"] > time.time():
                j.state = "scheduled"  # scheduler picks it up when due
            else:
                j.state = "queued"
                self.q.put(j)
        self._persist()

    def retry(self, jid):
        j = self._find(jid)
        if j and j.state in ("error", "cancelled"):
            j.cancel, j.paused, j.state, j.pct, j.error = False, False, "queued", 0, ""
            self.q.put(j)
        self._persist()

    def clear_finished(self):
        with self.lock:
            self.jobs = [j for j in self.jobs if j.state in ("queued", "scheduled", "paused", "downloading", "processing")]
        self._persist()


def search_youtube(query, n=12):
    o = _base_opts()
    o.update(extract_flat=True, skip_download=True)
    with yt_dlp.YoutubeDL(o) as y:
        info = y.extract_info(f"ytsearch{n}:{query}", download=False)
    return [entry_view(e, i) for i, e in enumerate(info.get("entries", []) or [], 1) if e]


class Subscriptions:
    """Follow a channel/playlist: check periodically, queue only videos newer than the last seen one."""
    def __init__(self, mgr):
        self.m, self.st = mgr, mgr.store
        threading.Thread(target=self._loop, daemon=True).start()

    def add(self, url, interval=3600, mode="video", quality="best", afmt="mp3"):
        o = _base_opts()
        o.update(extract_flat="in_playlist", skip_download=True, playlistend=1)
        with yt_dlp.YoutubeDL(o) as y:
            info = y.extract_info(url, download=False)
        ents = [e for e in info.get("entries") or [] if e]
        last = ents[0]["id"] if ents else None  # existing videos count as already seen
        self.st.q("INSERT OR REPLACE INTO subs(url,title,interval,last_id,last_check,spec) VALUES(?,?,?,?,?,?)",
                  (url, info.get("title") or url, max(60, int(interval)), last, time.time(),
                   json.dumps({"mode": mode, "quality": quality, "afmt": afmt})))
        return {"title": info.get("title"), "last_id": last}

    def list(self):
        return self.st.q("SELECT id,url,title,interval,last_id,last_check,paused FROM subs")

    def remove(self, sid):
        self.st.q("DELETE FROM subs WHERE id=?", (sid,))

    def check(self, row):
        o = _base_opts()
        o.update(extract_flat="in_playlist", skip_download=True, playlistend=30)
        with yt_dlp.YoutubeDL(o) as y:
            info = y.extract_info(row["url"], download=False)
        ids = [e["id"] for e in info.get("entries") or [] if e and e.get("id")]
        new = ids[:ids.index(row["last_id"])] if row["last_id"] in ids else (ids if row["last_id"] else [])
        spec = json.loads(row.get("spec") or "{}")
        if new:
            urls = ["https://www.youtube.com/watch?v=" + i for i in reversed(new)]
            self.m.add(urls, spec.get("mode", "video"), spec.get("quality", "best"), spec.get("afmt", "mp3"))
            self.st.q("UPDATE subs SET last_id=? WHERE id=?", (new[0], row["id"]))
        self.st.q("UPDATE subs SET last_check=? WHERE id=?", (time.time(), row["id"]))
        return new

    def _loop(self):
        while True:
            time.sleep(30)
            for r in self.st.q("SELECT * FROM subs WHERE paused=0"):
                if time.time() - (r["last_check"] or 0) >= r["interval"]:
                    try:
                        self.check(r)
                    except Exception:
                        self.st.q("UPDATE subs SET last_check=? WHERE id=?", (time.time(), r["id"]))
