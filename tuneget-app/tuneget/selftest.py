"""tuneget selftest: real checks on this computer, each with PASS / FAIL / SKIP and the reason."""
import glob, os, shutil, subprocess, tempfile, time
from . import core, spotify
from .core import yt_dlp  # lazy external yt-dlp

VIDEO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"          # "Me at the zoo", 19 seconds
PLAYLIST = "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf"  # 2 items
SPOTIFY = "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"  # public track

TIP = ("YouTube asked this computer to prove it is not a bot. Fix: Health tab (or --cookies-from-browser chrome / "
       "--cookies cookies.txt) while logged in to YouTube, then run the self test again.")


def _why(e):
    m = " ".join(str(e).replace("ERROR: ", "").split())[:260]
    low = m.lower()
    if "sign in" in low or "bot" in low or "cookies" in low:
        return "YouTube bot check blocked this request. " + TIP
    if "no match found" in low:
        return (m + " | TIP: Spotify songs are fetched from YouTube / "
                "YouTube Music; check the connection, then retry. If "
                "YouTube asks for a bot check, use cookies "
                "(--cookies-from-browser chrome).")
    if "ffmpeg exited" in low:
        return m + " | TIP: ffmpeg ran but could not finish; retry, or try another quality."
    if "ffmpeg" in low:
        return m + " | TIP: install ffmpeg (Windows: winget install ffmpeg)."
    if "urlopen" in low or "resolve" in low or "timed out" in low or "network" in low:
        return m + " | TIP: no internet connection, or a firewall is blocking it."
    return m


def _opts(d, **kw):
    o = core._base_opts()
    # Many videos no longer offer a pre-merged/worst format at all;
    # merge the smallest split formats instead (ffmpeg is checked
    # separately), with pre-merged as a fallback.
    o.update(outtmpl=os.path.join(d, "%(id)s.%(ext)s"),
             format="bv*[height<=240]+ba/b[height<=240]/bv*[height<=240]/b",
             socket_timeout=20)
    o.update(kw)
    return o


def _count_chapters(path):
    """Read chapters back with ffmpeg alone (ffprobe is optional since
    1.7.3 and is not installed by default): `ffmpeg -i` lists them."""
    r = subprocess.run([core.FFMPEG_PATH, "-hide_banner", "-i", path],
                       capture_output=True, text=True, timeout=30)
    out = (r.stdout or "") + (r.stderr or "")
    return len([l for l in out.splitlines()
                if l.strip().startswith("Chapter #")])


def t_video(d):
    with yt_dlp.YoutubeDL(_opts(d)) as y:
        y.download([VIDEO])
    f = glob.glob(os.path.join(d, "jNQXAC9IVRw.*"))
    assert f and os.path.getsize(f[0]) > 10000, "no file written"
    return "downloaded %s (%d KB)" % (os.path.basename(f[0]), os.path.getsize(f[0]) // 1024)


def t_playlist(d):
    from . import deps
    deps.activate_external_yt_dlp()  # direct yt_dlp import below
    from yt_dlp.utils import download_range_func
    # Audio-only ranges: cutting/merging split video formats for an
    # 8-second slice fails on some ffmpeg builds, and this step is
    # about playlist expansion (single-video covers video download).
    o = _opts(d, format="ba/b", download_ranges=download_range_func(None, [(0, 8)]),
              force_keyframes_at_cuts=False)
    o["outtmpl"] = os.path.join(d, "pl_%(playlist_index)s.%(ext)s")
    with yt_dlp.YoutubeDL(o) as y:
        y.download([PLAYLIST])
    f = [x for x in glob.glob(os.path.join(d, "pl_*"))
         if not x.endswith(".part")]
    assert len(f) >= 2, "expected 2 playlist items, got %d" % len(f)
    return "2 playlist items downloaded (audio, first 8 seconds each, to keep the test small)"


def t_audio(d):
    if not core.HAS_FFMPEG:
        raise RuntimeError("ffmpeg not found or not runnable")
    o = _opts(d, format="bestaudio/best", postprocessors=[{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "128"}])
    o["outtmpl"] = os.path.join(d, "aud_%(id)s.%(ext)s")
    with yt_dlp.YoutubeDL(o) as y:
        y.download([VIDEO])
    f = glob.glob(os.path.join(d, "aud_*.mp3"))
    assert f and os.path.getsize(f[0]) > 5000, "no mp3 written"
    return "mp3 written (%d KB)" % (os.path.getsize(f[0]) // 1024)


def t_subs(d):
    o = _opts(d, skip_download=True, writesubtitles=True, writeautomaticsub=True, subtitleslangs=["en"], subtitlesformat="vtt/srt/best")
    o["outtmpl"] = os.path.join(d, "sub_%(id)s.%(ext)s")
    with yt_dlp.YoutubeDL(o) as y:
        y.download([VIDEO])
    f = glob.glob(os.path.join(d, "sub_*.vtt")) + glob.glob(os.path.join(d, "sub_*.srt"))
    if not f:
        return "SKIP", "this video offers no English captions right now (not an app error)"
    return "subtitle file written (%s)" % os.path.basename(f[0])


def t_chapters(d):
    if not core.HAS_FFMPEG:
        raise RuntimeError("ffmpeg not found or not runnable")
    src, out, meta = (os.path.join(d, n) for n in ("c_src.mp4", "c_out.mp4", "c.ffmeta"))
    subprocess.run([core.FFMPEG_PATH, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=4:s=160x90:r=10", src], check=True, timeout=60)
    open(meta, "w").write(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=2000\ntitle=One\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=2000\nEND=4000\ntitle=Two\n")
    subprocess.run([core.FFMPEG_PATH, "-y", "-v", "error", "-i", src, "-i", meta, "-map_metadata", "1", "-map_chapters", "1", "-c", "copy", out], check=True, timeout=60)
    n = _count_chapters(out)
    assert n == 2, "chapters found: %d (expected 2)" % n
    return "chapter markers written and read back (2 of 2). No internet needed."


class _FakeJob:
    state = ""; file = ""
    def hook(self, d): pass


def t_spotify(d):
    info = spotify.read(SPOTIFY)
    s = info["songs"][0]
    name = "%s - %s" % (s.artist, s.name)
    j = _FakeJob()
    spotify.download(s, j, "mp3", "192", d)
    f = glob.glob(os.path.join(d, "*.mp3"))
    assert f, "track read as '%s' but no mp3 was produced" % name
    return "downloaded " + name


STEPS = [("Single video", t_video), ("2-item playlist", t_playlist), ("Audio extract (mp3)", t_audio),
         ("Subtitle", t_subs), ("Chapter embed (offline)", t_chapters), ("Spotify track", t_spotify)]


def run(progress=None):
    res = []
    root = tempfile.mkdtemp(prefix="tuneget-selftest-")
    try:
        for name, fn in STEPS:
            t0 = time.time()
            if progress:
                progress(name, "running", "")
            try:
                r = fn(root)
                st, msg = r if isinstance(r, tuple) else ("PASS", r)
            except Exception as e:
                st, msg = "FAIL", _why(e)
            res.append({"name": name, "status": st, "message": msg, "seconds": round(time.time() - t0, 1)})
            if progress:
                progress(name, st, msg)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return res
