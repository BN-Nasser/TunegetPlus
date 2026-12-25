"""Spotify support via an EXTERNAL spotdl (not bundled since 1.7.0).

spotdl (MIT, https://github.com/spotdl/spotify-downloader) reads the
track list from Spotify, finds the matching audio on YouTube / YouTube
Music and downloads and tags it. Tuneget runs it in its own subprocess
(tuneget/spotdl_worker.py) under a real Python interpreter, importing
from the user-managed folder or the user's own existing spotdl -- see
deps.resolve_spotdl(). If spotdl is missing, Spotify features raise a
clear MissingDep (install/repair state) and everything else in Tuneget
keeps working; the public embed preview below needs no spotdl at all.
"""
import json
import os
import re
import shutil
import subprocess
import urllib.request

from . import deps

_RE = re.compile(r"open\.spotify\.com/(?:intl-[a-z]+/)?"
                 r"(playlist|album|track|artist)/([A-Za-z0-9]+)")


def is_spotify(url):
    return bool(_RE.search(url or ""))


class Song(dict):
    """A spotdl Song as plain data (attribute + item access)."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            return None


def available():
    """The working external spotdl, or None."""
    sp = deps.resolve_spotdl()
    return sp if sp and sp.get("working") else None


def _require():
    sp = available()
    if not sp:
        raise deps.MissingDep(
            "spotdl",
            "Spotify needs spotdl, which Tuneget does not bundle (to "
            "stay small) and which is not installed yet. Install it "
            "for your user (~42 MB from PyPI, no admin) from Settings "
            "> Dependencies or `tg deps install spotdl` -- or point "
            "TUNEGET_SPOTDL at a spotdl you already have. YouTube and "
            "local features keep working without it.")
    return sp


def _worker_code():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "spotdl_worker.py")
    with open(path, encoding="utf-8") as f:
        return f.read()


def _settings(fmt, bitrate):
    from . import core
    from .core import SETTINGS
    core.refresh_ffmpeg()
    args = []
    if core.HAS_FFMPEG and core.FFMPEG_LOCATION:
        args.append('--ffmpeg-location "%s"' % core.FFMPEG_LOCATION)
    if shutil.which("node"):
        args.append("--js-runtimes node")
    if SETTINGS["cookies_file"]:
        args.append('--cookies "%s"' % SETTINGS["cookies_file"])
    if SETTINGS["cookies_browser"]:
        args.append("--cookies-from-browser " + SETTINGS["cookies_browser"])
    return {"format": fmt,
            "bitrate": (bitrate + "k") if str(bitrate).isdigit() else "auto",
            "ffmpeg": core.FFMPEG_PATH if core.HAS_FFMPEG else None,
            "yt_dlp_args": " ".join(args) or None}


def _run(req, job=None, timeout=None):
    """Run one worker request; forward progress events to the job."""
    sp = _require()
    env = dict(os.environ, PYTHONNOUSERSITE="1",
               PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.Popen(
        [sp["python"], "-c", _worker_code(), sp.get("site_packages") or ""],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, env=env)
    try:
        proc.stdin.write(json.dumps(req))
        proc.stdin.close()
    except BrokenPipeError:
        pass
    result = None
    try:
        for line in proc.stdout:
            line = line.strip()
            if not line.startswith("{"):
                continue  # spotdl chatter never corrupts the protocol
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("event") == "progress" and job is not None:
                job.pct = msg.get("pct") or job.pct
                job.speed = msg.get("speed") or 0
                job.eta = msg.get("eta") or 0
                if msg.get("status") == "finished":
                    job.state = "processing"
            elif msg.get("event") == "processing" and job is not None:
                job.state = "processing"
            elif msg.get("event") == "path" and job is not None:
                job.file = msg.get("path") or job.file
            elif "ok" in msg:
                result = msg
            if job is not None and getattr(job, "cancel", False):
                proc.terminate()
                raise RuntimeError("cancelled")
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise RuntimeError("spotdl timed out")
    if result is None:
        err = ""
        try:
            err = (proc.stderr.read() or "")[-400:]
        except Exception:
            pass
        raise RuntimeError("spotdl worker failed (exit %s). %s"
                           % (proc.returncode, err.strip()))
    if not result.get("ok"):
        raise RuntimeError(result.get("error") or "spotdl failed")
    return result


def read(url, fmt="mp3", bitrate="192"):
    """-> {name, kind, songs:[Song]} via the external spotdl."""
    r = _run({"op": "read", "url": url,
              "settings": _settings(fmt, bitrate)})
    m = _RE.search(url)
    return {"name": r.get("name") or "Spotify",
            "kind": m.group(1) if m else "track",
            "songs": [Song(s) for s in r.get("songs") or []]}


def download(song, job, fmt, bitrate, outdir):
    r = _run({"op": "download", "song": dict(song), "outdir": str(outdir),
              "settings": _settings(fmt, bitrate)}, job=job)
    return r["path"]


def preview_fast(url):
    """Fast public preview via Spotify embed page (no spotdl needed).
    Returns {name, kind, entries:[{index,title,artist,duration,url}]}
    or None."""
    m = _RE.search(url)
    if not m:
        return None
    kind, sid = m.group(1), m.group(2)
    req = urllib.request.Request(
        f"https://open.spotify.com/embed/{kind}/{sid}",
        headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        html = r.read().decode("utf-8", "replace")
    mm = re.search(r'<script id="__NEXT_DATA__" type="application/json">'
                   r"(.*?)</script>", html, re.S)
    if not mm:
        return None
    data = json.loads(mm.group(1))

    def find(o, k):
        if isinstance(o, dict):
            if k in o:
                return o[k]
            for v in o.values():
                r = find(v, k)
                if r is not None:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = find(v, k)
                if r is not None:
                    return r

    tracks = find(data, "trackList") or []
    entries = []
    for i, t in enumerate(tracks, 1):
        uri = t.get("uri", "")
        tid = uri.rsplit(":", 1)[-1] if uri else ""
        entries.append({
            "index": i,
            "title": f"{t.get('subtitle','')} - {t.get('title','')}"
                     .strip(" -"),
            "duration": (t.get("duration") or 0) / 1000 or None,
            "url": f"https://open.spotify.com/track/{tid}" if tid else url,
            "thumb": None})
    cover = find(data, "coverArt")
    thumb = None
    if isinstance(cover, dict):
        srcs = cover.get("sources") or []
        if srcs:
            thumb = srcs[0].get("url")
    return {"name": find(data, "name") or "Spotify", "kind": kind,
            "entries": entries, "thumbnail": thumb}
