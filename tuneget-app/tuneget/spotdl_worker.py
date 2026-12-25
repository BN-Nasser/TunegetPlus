"""spotdl worker: runs INSIDE the user's external spotdl environment.

Tuneget does not bundle spotdl (1.7.0). This small script is executed by
a real Python interpreter with the user-managed (or the user's own
system) spotdl on sys.path:

    python -c <this file> <site-packages-or-empty>

Protocol: one JSON request on stdin, JSON lines on stdout:
  {"op": "health"}                          -> {"ok": true, "version": ...}
  {"op": "read", "url": ..., "settings": {...}}
      -> {"ok": true, "name": ..., "kind": ..., "songs": [{...}, ...]}
  {"op": "download", "song": {...}, "outdir": ..., "settings": {...}}
      -> {"event": "progress", "pct": ..., "speed": ..., "eta": ...}*
         {"ok": true, "path": ...} | {"ok": false, "error": ...}

It imports nothing from tuneget, so it works in any spotdl environment.
"""
import json
import logging
import os
import sys


class _LastError(logging.Handler):
    """Remember spotdl's last error so a failed download can say why,
    instead of a generic 'no match found or download failed'."""

    def __init__(self):
        # spotdl logs download failures at DEBUG, not ERROR.
        super().__init__(level=logging.DEBUG)
        self.last = ""

    def emit(self, record):
        try:
            msg = record.getMessage().strip()
        except Exception:
            return
        low = msg.lower()
        if msg and (record.levelno >= logging.ERROR
                    or "error" in low or "failed" in low):
            self.last = msg[:300]


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def make_client(settings):
    from spotdl import Spotdl
    from spotdl.utils.config import DEFAULT_CONFIG
    s = {"format": settings.get("format", "mp3"),
         "bitrate": settings.get("bitrate", "192k"),
         "audio_providers": ["youtube-music", "youtube"],
         "threads": 1, "simple_tui": True, "overwrite": "skip"}
    if settings.get("ffmpeg"):
        s["ffmpeg"] = settings["ffmpeg"]
    if settings.get("yt_dlp_args"):
        s["yt_dlp_args"] = settings["yt_dlp_args"]
    return Spotdl(client_id=DEFAULT_CONFIG["client_id"],
                  client_secret=DEFAULT_CONFIG["client_secret"],
                  headless=True, downloader_settings=s)


class Tracker:
    def yt_dlp_progress_hook(self, d):
        try:
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes") or 0
            emit({"event": "progress",
                  "pct": (done * 100.0 / total) if total else 0,
                  "speed": d.get("speed") or 0,
                  "eta": d.get("eta") or 0,
                  "status": d.get("status") or ""})
        except Exception:
            pass

    def ffmpeg_progress_hook(self, p):
        emit({"event": "processing"})

    def set_path(self, p):
        emit({"event": "path", "path": str(p)})

    def __getattr__(self, name):  # notify_* / update: not needed
        return lambda *a, **k: None


class Handler:
    def get_new_tracker(self, song):
        return Tracker()

    def __getattr__(self, name):
        return lambda *a, **k: None


def main():
    site = sys.argv[1] if len(sys.argv) > 1 else ""
    if site:
        sys.path.insert(0, site)
    # Honour a system/corporate CA bundle: spotdl's tree ships certifi,
    # which otherwise ignores SSL_CERT_FILE and fails behind a proxy
    # with a private CA ("self-signed certificate in certificate chain").
    ca = os.environ.get("SSL_CERT_FILE")
    if ca and os.path.isfile(ca):
        os.environ.setdefault("REQUESTS_CA_BUNDLE", ca)
        os.environ.setdefault("CURL_CA_BUNDLE", ca)
        try:
            import certifi
            certifi.where = lambda: ca
        except Exception:
            pass
    req = json.loads(sys.stdin.read() or "{}")
    op = req.get("op")
    try:
        if op == "health":
            import importlib.metadata as md
            import spotdl  # noqa: F401
            emit({"ok": True, "version": md.version("spotdl")})
            return 0
        settings = req.get("settings") or {}
        client = make_client(settings)
        if op == "read":
            songs = client.search([req["url"]])
            out = []
            for song in songs:
                d = {k: v for k, v in vars(song).items()
                     if isinstance(v, (str, int, float, bool, list,
                                       type(None)))}
                out.append(d)
            name = (songs[0].list_name if songs
                    and getattr(songs[0], "list_name", None)
                    else (songs[0].name if songs else "Spotify"))
            emit({"ok": True, "name": name, "songs": out})
            return 0
        if op == "download":
            from spotdl.types.song import Song
            fields = set(Song.__dataclass_fields__) \
                if hasattr(Song, "__dataclass_fields__") else None
            data = req["song"]
            if fields:
                data = {k: v for k, v in data.items() if k in fields}
            song = Song(**data)
            dl = client.downloader
            dl.settings["output"] = (str(req["outdir"])
                                     + "/{artists} - {title}.{output-ext}")
            dl.progress_handler = Handler()
            capture = _LastError()
            loggers = [logging.getLogger(), logging.getLogger("spotdl")]
            levels = [(lg, lg.level) for lg in loggers]
            for lg in loggers:
                lg.addHandler(capture)
                if lg.level == logging.NOTSET or lg.level > logging.DEBUG:
                    lg.setLevel(logging.DEBUG)
            try:
                _song, path = dl.search_and_download(song)
            finally:
                for lg, level in levels:
                    lg.removeHandler(capture)
                    lg.setLevel(level)
            if not path:
                detail = capture.last
                emit({"ok": False,
                      "error": "No match found or download failed"
                               + (": " + detail if detail else "")})
                return 1
            emit({"ok": True, "path": str(path)})
            return 0
        emit({"ok": False, "error": "unknown op: %r" % op})
        return 2
    except Exception as e:  # report, never traceback into the protocol
        emit({"ok": False, "error": str(e)[:500]})
        return 1


if __name__ == "__main__":
    sys.exit(main())
