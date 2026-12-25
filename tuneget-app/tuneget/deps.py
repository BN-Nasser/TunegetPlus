"""External dependency manager: heavy / fast-moving tools live with the user,
not inside the Tuneget package.

Why this exists
---------------
Mohamed's rule: the program stays small. ffmpeg (a ~65 MB download on
Linux x64, ~206 MB on Windows x64; ~181 MB / ~173 MB installed) must NOT
be bundled into the Snap / .deb / .exe. ffprobe is optional since 1.7.3:
no Tuneget feature needs it (merging, mp3, chapters, subtitles and
Spotify all run on ffmpeg alone; the self test reads chapters back with
ffmpeg itself), so the managed install extracts ffmpeg ONLY -- half the
installed size of the old ffmpeg+ffprobe pair. An ffprobe that already
exists is still paired and used; a managed one is added only when the
user explicitly asks (Settings / ``tg deps install ffprobe``).
On first need Tuneget asks the user, then installs a verified copy into the
user's own data folder and connects to it. After that first consent the copy
is kept up to date automatically (checked at most once a day, in the
background, never while a download is running, old copy kept until the new
one proves it runs).

What is managed here
--------------------
* ffmpeg -- NOT bundled anywhere. An existing usable copy is always
  reused and never downloaded again: ``TUNEGET_FFMPEG`` env and a path
  the user picked in Settings win outright; otherwise the managed copy,
  ``PATH`` and well-known install locations are all probed and the
  newest runnable version wins (ties prefer the system copy). A download
  happens only when nothing runnable exists or the existing copy is
  genuinely old (pre-6.0 release, or an FFmpeg-Builds autobuild older
  than the latest) -- and then only after consent / with auto-update
  enabled. A missing ffprobe NEVER triggers a download (1.7.3). A
  working copy whose version cannot be parsed is used as-is, never
  force-replaced.
  A candidate only counts if ``-version`` actually runs (a binary that
  exists but cannot load its libraries is exactly how the Snap 1.4.0
  "merging of multiple formats but ffmpeg is not installed" bug happened).
  Note on Snap: strict confinement cannot execute the *host's* ffmpeg
  (``/usr/bin/ffmpeg`` on the host is outside the sandbox; system-files
  grants read/write, not execute, and AppArmor blocks executing host
  binaries), so inside the Snap an existing system ffmpeg/yt-dlp/spotdl/
  rich cannot be reused and the managed copy lives in the Snap user
  data folder (``$SNAP_USER_DATA/deps``) -- installed after the user's
  consent, still not part of the snap package itself. Outside Snap
  (.deb / pip / source / .exe) existing copies ARE reused as above.
* yt-dlp -- NOT bundled since 1.7.0 (the old ~10 MB baseline is gone;
  Mohamed: nothing bundled, keep the program small). An existing system
  yt-dlp (pip/pipx/apt/Homebrew package, or the ``yt-dlp`` command) that
  is current is reused and never downloaded again; otherwise, after the
  first consent, the newest PyPI wheel is installed into the user folder
  and kept current. Without yt-dlp, YouTube features show a clear
  install/repair state instead of crashing.
* spotdl -- NOT bundled since 1.7.0. It is a library API with a large
  native tree (curl_cffi, rapidfuzz, pydantic-core, ...), so it lives in
  a user-managed folder (<deps>/spotdl/current/site-packages) and runs
  in its own subprocess under a real Python interpreter -- isolated from
  Tuneget, atomically swappable, rolled back if an update breaks it.
  Consent is asked on first Spotify use; an existing working spotdl
  (pip/pipx/system) is reused, newest wins. Without it, Spotify shows
  an install/repair state and everything else keeps working.
* rich -- NOT bundled since 1.7.0; same user-managed install, used by
  the terminal dashboard. Without it the CLI is plain text.
The only bundled library left is pywebview (+ bottle/proxy_tools,
~1.8 MB): it is the desktop window that shows the consent dialog
itself, and its GTK/WebKit backend must match the system.

Background updates never block the app: checking, downloading and
staging run in a background thread while the UI and downloads keep
working. If a download is using the current ffmpeg, the verified new
copy waits in ``ffmpeg/pending`` and the atomic swap happens only once
nothing is running (a watcher thread applies it then, or the next
start/update does); yt-dlp always activates on the next start. A failed
background update leaves the working copy untouched and is reported
only in Settings / ``tg deps status``.

Safety: HTTPS only, pinned first-install builds with SHA-256, update
archives verified against the digest published by GitHub/PyPI, extraction
restricted to the expected members (no path traversal, no symlinks),
staging + atomic rename with the previous copy kept for rollback, no sudo /
admin, no silent first download.
"""
import glob
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zipfile

# --------------------------------------------------------------------------
# Sources (official / trusted only)
# --------------------------------------------------------------------------
# First install is a pinned yt-dlp/FFmpeg-Builds autobuild -- the same builds
# yt-dlp itself recommends. Updates follow that repo's latest release and
# are verified against the SHA-256 digest GitHub publishes for each asset.
_FFMPEG_TAG = "autobuild-2026-12-23-20-07"
_FFMPEG_BASE = ("https://github.com/yt-dlp/FFmpeg-Builds/releases/download/"
                + _FFMPEG_TAG + "/")
PINNED_FFMPEG = {
    "linux-x64": {
        "file": "ffmpeg-N-130654-g60d0ee1d1e-linux64-gpl.tar.xz",
        "size": 65044916, "installed_size": 180711152,
        "ffprobe_size": 180469424,
        "sha256": "655fedb21033f96b41ba31fbb8f94292cfeedc5ba0a0eda06029b6f60b58f9fe",
    },
    "linux-arm64": {
        "file": "ffmpeg-N-130654-g60d0ee1d1e-linuxarm64-gpl.tar.xz",
        "size": 54852496, "installed_size": 137375976,
        "ffprobe_size": 137113832,
        "sha256": "e1686797031e1303d123a9c7577b8120ca9c87772ee72977fadd54763029f19a",
    },
    "win-x64": {
        "file": "ffmpeg-N-130654-g60d0ee1d1e-win64-gpl.zip",
        "size": 206393819, "installed_size": 173365760,
        "ffprobe_size": 173147136,
        "sha256": "fb42ab1220387c6368cc549ace29d9750ba40540e151a731e1a90d0e45b14a8b",
    },
    "win-arm64": {
        "file": "ffmpeg-N-130654-g60d0ee1d1e-winarm64-gpl.zip",
        "size": 146598633, "installed_size": 101098496,
        "ffprobe_size": 100918272,
        "sha256": "4c7297675e3a835f3c343a4f7f1c0871e5027a2cbe553a98ce5c0c0454253569",
    },
}
_FFMPEG_ASSET_SUFFIX = {
    "linux-x64": "-linux64-gpl.tar.xz",
    "linux-arm64": "-linuxarm64-gpl.tar.xz",
    "win-x64": "-win64-gpl.zip",
    "win-arm64": "-winarm64-gpl.zip",
}
FFMPEG_SOURCE_NAME = "yt-dlp/FFmpeg-Builds (GitHub)"
FFMPEG_LATEST_API = ("https://api.github.com/repos/yt-dlp/FFmpeg-Builds/"
                     "releases/latest")
YT_DLP_PYPI_API = "https://pypi.org/pypi/yt-dlp/json"
YT_DLP_SOURCE_NAME = "PyPI (yt-dlp)"
CHECK_INTERVAL = 24 * 3600  # default: check once a day (configurable)
CHECK_INTERVAL_CHOICES_HOURS = (1, 6, 12, 24, 72, 168, 0)  # 0 = off
# FFmpeg-Builds publishes an autobuild every day; re-downloading ~65 MB
# daily would be wasteful, so the managed ffmpeg auto-updates at most
# monthly (manual `tg deps update` always applies the newest build).
FFMPEG_AUTO_UPDATE_INTERVAL = 30 * 24 * 3600
# A system ffmpeg release at or above this is "current enough": it belongs
# to the user's package manager and Tuneget never downloads a duplicate
# just because a newer master autobuild exists. Older releases (or an
# autobuild older than the latest autobuild) get a managed update.
MIN_CURRENT_FFMPEG = (6, 0)
UNKNOWN_VERSION = "unknown"  # runs fine, version string unparseable

# Live install progress, polled by the UI / CLI.
# state: idle|checking|downloading|installing|ready|done|error
# ("ready" = downloaded + verified in staging, activates when idle /
# on next start; the running copy is never swapped mid-download).
STATE = {"state": "idle", "what": "", "pct": 0, "message": "", "error": "",
         "background": False, "size": None, "updated_at": None}
_lock = threading.Lock()
_op_lock = threading.RLock()  # one install/update at a time (re-entrant: install_all nests)
_probe_cache = {}  # (path, name, mtime, size) -> version string or None


class DepsError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# Locations
# --------------------------------------------------------------------------
def platform_key(system=None, machine=None):
    system = (system or sys.platform).lower()
    machine = (machine or platform.machine()).lower()
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64",
            "arm64": "arm64"}.get(machine, machine)
    if system.startswith("win"):
        return "win-" + arch
    if system == "darwin":
        return "darwin-" + arch
    return "linux-" + arch


def deps_root():
    """User-level folder for managed dependencies (never inside the package).

    TUNEGET_DEPS_DIR > TUNEGET_HOME/deps > $SNAP_USER_DATA/deps (Snap strict
    confinement: the snap's own user data, writable and executable) >
    %LOCALAPPDATA%\\Tuneget\\deps > ~/Library/Application Support/Tuneget/deps
    > $XDG_DATA_HOME/tuneget/deps (~/.local/share/tuneget/deps).
    """
    env = os.environ.get("TUNEGET_DEPS_DIR")
    if env:
        return os.path.abspath(os.path.expanduser(env))
    home = os.environ.get("TUNEGET_HOME")
    if home:
        return os.path.join(os.path.abspath(os.path.expanduser(home)), "deps")
    snap_data = os.environ.get("SNAP_USER_DATA")
    if snap_data:
        return os.path.join(snap_data, "deps")
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "Tuneget", "deps")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library",
                            "Application Support", "Tuneget", "deps")
    xdg = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share")
    return os.path.join(xdg, "tuneget", "deps")


def _state_path():
    return os.path.join(deps_root(), "state.json")


def load_state():
    try:
        with open(_state_path(), encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict):
            return st
    except Exception:
        pass
    return {}


def save_state(st):
    root = deps_root()
    os.makedirs(root, exist_ok=True)
    tmp = _state_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _state_path())  # atomic


def _update_state(**kw):
    with _lock:
        st = load_state()
        st.update(kw)
        save_state(st)
        return st


# --------------------------------------------------------------------------
# Probing / discovery
# --------------------------------------------------------------------------
def probe_binary(path, name="ffmpeg"):
    """Run ``<path> -version``; return the version string or None.

    Existence is not enough -- the binary must actually run. A binary
    that runs but whose version cannot be parsed returns
    UNKNOWN_VERSION: it is usable and must not trigger a download.
    Results are cached by (path, mtime, size) so status polling never
    spawns processes repeatedly."""
    if not path or not os.path.isfile(path):
        return None
    try:
        st = os.stat(path)
        key = (os.path.abspath(path), name, st.st_mtime, st.st_size)
    except OSError:
        return None
    if key in _probe_cache:
        return _probe_cache[key]
    version = None
    try:
        r = subprocess.run([path, "-hide_banner", "-version"],
                           capture_output=True, text=True, timeout=15)
        out = (r.stdout or "") + (r.stderr or "")
        if r.returncode == 0:
            m = re.search(re.escape(name) + r" version (\S+)", out)
            if m:
                version = m.group(1)
            elif name in out.lower():
                version = UNKNOWN_VERSION
    except Exception:
        version = None
    _probe_cache[key] = version
    return version


def _version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "")))


def ffmpeg_version_key(v):
    """Comparable key for an ffmpeg version string, or None if unknown.

    FFmpeg-Builds autobuilds look like ``N-130654-g60d0ee1d1e`` (master,
    newer than any release); distro builds look like ``7.1.1`` / ``6.0``.
    """
    v = str(v or "")
    m = re.match(r"N-(\d+)", v)
    if m:
        return (2, int(m.group(1)), 0, 0)
    m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", v)
    if m:
        return (1, int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
    return None


def _offer_ffmpeg_version(offer):
    """Version an install offer would provide, from its file name."""
    m = re.search(r"ffmpeg-(N-\d+|\d+\.\d+(?:\.\d+)?)",
                  (offer or {}).get("file") or "")
    return m.group(1) if m else None


def ffmpeg_update_needed(version, latest_offer=None):
    """True only when an existing ffmpeg is genuinely old.

    Unknown/unparseable-but-running -> False (use it, never force a
    download). Autobuild -> only if older than the latest autobuild.
    Release -> only if below MIN_CURRENT_FFMPEG; a current system
    release is never duplicated just because master moved on."""
    key = ffmpeg_version_key(version)
    if key is None:
        return False
    if key[0] == 2:  # autobuild channel: compare build numbers
        latest = ffmpeg_version_key(_offer_ffmpeg_version(latest_offer))
        return bool(latest and latest[0] == 2 and key < latest)
    return (key[1], key[2]) < MIN_CURRENT_FFMPEG


def _exe(name):
    return name + (".exe" if sys.platform.startswith("win") else "")


def managed_ffmpeg_dir():
    return os.path.join(deps_root(), "ffmpeg", "current", "bin")


def pending_ffmpeg_dir():
    return os.path.join(deps_root(), "ffmpeg", "pending", "bin")


def _known_locations(name="ffmpeg"):
    exe = _exe(name)
    out = []
    if sys.platform.startswith("win"):
        for base in (os.environ.get("LOCALAPPDATA", ""),
                     os.environ.get("ProgramData", ""),
                     os.path.expanduser("~")):
            if not base:
                continue
            out += [os.path.join(base, "Microsoft", "WinGet", "Links", exe),
                    os.path.join(base, "chocolatey", "bin", exe),
                    os.path.join(base, "scoop", "shims", exe)]
    elif sys.platform == "darwin":
        out += ["/opt/homebrew/bin/" + exe, "/usr/local/bin/" + exe,
                "/opt/local/bin/" + exe]
    else:
        out += ["/usr/bin/" + exe, "/usr/local/bin/" + exe,
                "/snap/bin/" + exe,
                os.path.join(os.path.expanduser("~"), ".local", "bin", exe)]
    return out


def ffmpeg_candidates():
    """[(path, source)] in priority order. Deliberately NO $SNAP/usr/bin:
    ffmpeg is not bundled in the package any more."""
    st = load_state()
    out = []
    env = os.environ.get("TUNEGET_FFMPEG")
    if env:
        out.append((env, "env"))
    custom = st.get("custom_ffmpeg")
    if custom:
        out.append((custom, "custom"))
    out.append((os.path.join(managed_ffmpeg_dir(), _exe("ffmpeg")),
                "managed"))
    found = shutil.which("ffmpeg")
    if found:
        out.append((found, "system"))
    for p in _known_locations():
        out.append((p, "system"))
    seen, uniq = set(), []
    for path, source in out:
        key = os.path.normcase(os.path.abspath(path)) if path else path
        if key not in seen:
            seen.add(key)
            uniq.append((path, source))
    return uniq


def _find_ffprobe(ffmpeg_path):
    """ffprobe paired with an ffmpeg: same folder first, then PATH,
    known locations, and the managed copy -- so an existing ffmpeg
    without ffprobe can pair with an ffprobe that already exists
    instead of downloading anything."""
    folder = os.path.dirname(os.path.abspath(ffmpeg_path))
    cands = [os.path.join(folder, _exe("ffprobe"))]
    found = shutil.which("ffprobe")
    if found:
        cands.append(found)
    cands += _known_locations("ffprobe")
    cands.append(os.path.join(managed_ffmpeg_dir(), _exe("ffprobe")))
    seen = set()
    for c in cands:
        key = os.path.normcase(os.path.abspath(c))
        if key not in seen:
            seen.add(key)
            if probe_binary(c, "ffprobe"):
                return c
    return None


def resolve_ffmpeg():
    """-> {path, ffprobe, version, source} or None.

    env / user-picked paths win outright (the user's explicit choice).
    Otherwise every runnable candidate (managed, PATH, known locations)
    is probed and the newest version wins; ties prefer the system copy
    (reuse what the user already has). Inside Snap a host ffmpeg that
    cannot actually execute simply fails its probe and is skipped --
    reuse is claimed only for a copy that really runs."""
    runnable = []
    for path, source in ffmpeg_candidates():
        version = probe_binary(path, "ffmpeg")
        if not version:
            continue
        if source in ("env", "custom"):
            return {"path": path, "ffprobe": _find_ffprobe(path),
                    "version": version, "source": source,
                    "dir": os.path.dirname(os.path.abspath(path))}
        runnable.append((path, source, version))
    if not runnable:
        return None

    def rank(item):
        path, source, version = item
        key = ffmpeg_version_key(version) or (0, 0, 0, 0)
        return (key, 1 if source == "system" else 0)

    path, source, version = max(runnable, key=rank)
    return {"path": path, "ffprobe": _find_ffprobe(path),
            "version": version, "source": source,
            "dir": os.path.dirname(os.path.abspath(path))}


def ffmpeg_install_offer():
    """What a first install would download, or None if this platform has no
    managed build (macOS: use Homebrew's ffmpeg -- Tuneget finds it)."""
    key = platform_key()
    pin = PINNED_FFMPEG.get(key)
    if not pin:
        return None
    return {"url": _FFMPEG_BASE + pin["file"], "file": pin["file"],
            "size": pin["size"], "installed_size": pin.get("installed_size"),
            "ffprobe_installed_size": pin.get("ffprobe_size"),
            "includes_ffprobe": False,
            "sha256": pin["sha256"], "tag": _FFMPEG_TAG,
            "source": FFMPEG_SOURCE_NAME, "dest": managed_ffmpeg_dir(),
            "platform": key}


# --------------------------------------------------------------------------
# Download + safe extraction
# --------------------------------------------------------------------------
def _open(url, opener=None):
    if not url.startswith("https://"):
        raise DepsError("Refusing non-HTTPS download: %s" % url)
    req = urllib.request.Request(url, headers={"User-Agent": "Tuneget"})
    return (opener or urllib.request.urlopen)(req, timeout=60)


def download_verified(url, dest, sha256, size=None, opener=None,
                      progress=None):
    """Stream to dest.part, verify SHA-256, then rename. On any failure the
    partial file is removed and the previous install is untouched."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    h = hashlib.sha256()
    got = 0
    cap = int(size * 1.2) + 1024 * 1024 if size else 600 * 1024 * 1024
    try:
        with _open(url, opener) as r, open(part, "wb") as f:
            while True:
                chunk = r.read(1024 * 256)
                if not chunk:
                    break
                got += len(chunk)
                if got > cap:
                    raise DepsError("Download larger than expected; aborted.")
                h.update(chunk)
                f.write(chunk)
                if progress and size:
                    progress(min(99, int(got * 100 / size)))
    except DepsError:
        _silent_remove(part)
        raise
    except Exception as e:
        _silent_remove(part)
        raise DepsError("Download failed: %s" % e)
    if sha256 and h.hexdigest().lower() != sha256.lower():
        _silent_remove(part)
        raise DepsError("Checksum mismatch -- the downloaded file was "
                        "discarded and nothing was installed.")
    os.replace(part, dest)
    return dest


def _silent_remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _safe_member_name(name):
    """Normalised archive member name, or None if it could escape dest."""
    name = name.replace("\\", "/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        return None
    return "/".join(parts)


def extract_ffmpeg_archive(archive, dest_bin, members=("ffmpeg",)):
    """Extract ONLY the requested bin/ members (ffmpeg by default since
    1.7.3 -- ffprobe is optional and halves the installed size when
    left out) from a yt-dlp/FFmpeg-Builds tar.xz/zip. Everything else
    (ffplay, docs, ...) is ignored; traversal/symlink members are
    refused. ``members=("ffprobe",)`` is the explicit on-demand path."""
    wanted = {_exe(m) for m in members}
    os.makedirs(dest_bin, exist_ok=True)
    found = {}
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                name = _safe_member_name(info.filename)
                if not name or info.is_dir():
                    continue
                # refuse symlinks stored in the zip
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    continue
                base = name.rsplit("/", 1)[-1]
                if base in wanted and "/bin/" in "/" + name:
                    target = os.path.join(dest_bin, base)
                    with z.open(info) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    found[base] = target
    else:
        with tarfile.open(archive, "r:*") as t:
            for member in t.getmembers():
                name = _safe_member_name(member.name)
                if not name or not member.isfile():  # no links/devices
                    continue
                base = name.rsplit("/", 1)[-1]
                if base in wanted and "/bin/" in "/" + name:
                    src = t.extractfile(member)
                    if src is None:
                        continue
                    target = os.path.join(dest_bin, base)
                    with src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    found[base] = target
    missing = wanted - set(found)
    if missing:
        raise DepsError("Archive did not contain %s" % ", ".join(
            sorted(missing)))
    for p in found.values():
        os.chmod(p, 0o755)
    return found


def extract_wheel(wheel, dest):
    """Safely unzip a pure-Python wheel (yt-dlp) into dest."""
    os.makedirs(dest, exist_ok=True)
    root = os.path.abspath(dest)
    with zipfile.ZipFile(wheel) as z:
        for info in z.infolist():
            name = _safe_member_name(info.filename)
            if not name or info.is_dir():
                continue
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                continue
            target = os.path.abspath(os.path.join(root, name))
            if not target.startswith(root + os.sep):
                raise DepsError("Unsafe path in wheel: %s" % info.filename)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    return dest


# --------------------------------------------------------------------------
# Install / update (atomic, with rollback)
# --------------------------------------------------------------------------
def _set_state(state, what="", pct=0, message="", error="",
               background=None, size=None):
    STATE.update(state=state, what=what, pct=pct, message=message,
                 error=error, updated_at=time.time())
    if background is not None:
        STATE["background"] = bool(background)
    if size is not None:
        STATE["size"] = size


def _swap_in_ffmpeg(staging, offer, version):
    """Atomically move a verified staging/pending tree to ffmpeg/current,
    keeping ffmpeg/previous for rollback. Caller ensures nothing is
    using the current copy right now."""
    root = os.path.join(deps_root(), "ffmpeg")
    current = os.path.join(root, "current")
    previous = os.path.join(root, "previous")
    # An ffprobe the user explicitly asked for (1.7.3+) survives the
    # swap; a legacy forced-pair ffprobe does not -- that is the shrink.
    explicit_probe = bool(load_state().get("ffprobe_optional"))
    old_probe = os.path.join(current, "bin", _exe("ffprobe"))
    keep_probe = old_probe if explicit_probe and \
        os.path.isfile(old_probe) else None
    shutil.rmtree(previous, ignore_errors=True)
    had_current = os.path.isdir(current)
    if had_current:
        os.replace(current, previous)
    try:
        os.replace(staging, current)
        if not probe_binary(os.path.join(current, "bin", _exe("ffmpeg")),
                            "ffmpeg"):
            raise DepsError("Installed ffmpeg failed its run check.")
    except Exception:
        shutil.rmtree(current, ignore_errors=True)
        if had_current and os.path.isdir(previous):
            os.replace(previous, current)  # rollback
        raise
    if keep_probe:
        dest = os.path.join(current, "bin", _exe("ffprobe"))
        if not os.path.isfile(dest):
            shutil.copy2(keep_probe, dest)
    else:
        # Rollback keeps ffmpeg only: the previous pair's ffprobe would
        # silently keep half the old size on disk forever.
        _silent_remove(os.path.join(previous, "bin", _exe("ffprobe")))
    _update_state(consent=True, declined_at=None, pending_ffmpeg=None,
                  ffmpeg={"version": version, "tag": offer.get("tag"),
                          "file": offer.get("file"),
                          "sha256": offer.get("sha256"),
                          "installed_at": time.time()})


def pending_ffmpeg():
    """A verified ffmpeg already downloaded in the background, waiting
    for an idle moment to activate -- or None."""
    rec = load_state().get("pending_ffmpeg") or {}
    if rec and probe_binary(os.path.join(pending_ffmpeg_dir(),
                                         _exe("ffmpeg")), "ffmpeg"):
        return rec
    return None


def apply_pending_ffmpeg(busy=None):
    """Activate a staged ffmpeg update, but only while nothing is using
    the current copy. Returns True if it swapped."""
    rec = pending_ffmpeg()
    if not rec or (busy and busy()):
        return False
    root = os.path.join(deps_root(), "ffmpeg")
    try:
        _swap_in_ffmpeg(os.path.join(root, "pending"), rec,
                        rec.get("version"))
    except Exception as e:
        _set_state("error", "ffmpeg", 0, "",
                   "Staged ffmpeg update failed (%s); the current copy "
                   "keeps working." % e)
        return False
    _set_state("done", "ffmpeg", 100,
               "ffmpeg %s updated in the background." % rec.get("version"))
    return True


def install_ffmpeg(offer=None, opener=None, busy=None, background=False):
    """Download, verify and stage a managed ffmpeg.

    The download itself always runs in the caller's thread (background
    threads call this, so the UI/downloads never block). The atomic
    swap into ffmpeg/current happens immediately only if nothing is
    using the current copy; while ``busy()`` the verified copy waits in
    ffmpeg/pending ("ready" state) and activates when idle / on the
    next start -- a running download is never disturbed. The previous
    copy is kept for rollback either way."""
    offer = offer or ffmpeg_install_offer()
    if not offer:
        raise DepsError(
            "No managed ffmpeg build for %s. Install ffmpeg with your "
            "system package manager (macOS: brew install ffmpeg) and "
            "Tuneget will find it." % platform_key())
    # Already downloaded and waiting? Never download it twice.
    pend = pending_ffmpeg()
    if pend and pend.get("tag") == offer.get("tag"):
        if apply_pending_ffmpeg(busy=busy):
            return resolve_ffmpeg()
        _set_state("ready", "ffmpeg", 100,
                   "ffmpeg %s is downloaded and will activate when the "
                   "current download finishes." % pend.get("version"),
                   background=background)
        return dict(resolve_ffmpeg() or {}, pending=pend)
    root = os.path.join(deps_root(), "ffmpeg")
    downloads = os.path.join(deps_root(), "downloads")
    os.makedirs(root, exist_ok=True)
    archive = os.path.join(downloads, offer["file"])
    staging = os.path.join(root, ".staging-%d" % os.getpid())
    shutil.rmtree(staging, ignore_errors=True)
    _set_state("downloading", "ffmpeg", 0,
               "Downloading ffmpeg (~%d MB) from %s"
               % (round(offer["size"] / 1e6), offer["source"]),
               background=background, size=offer.get("size"))
    try:
        download_verified(
            offer["url"], archive, offer["sha256"], offer["size"],
            opener=opener,
            progress=lambda p: _set_state("downloading", "ffmpeg", p,
                                          STATE["message"],
                                          background=background))
        _set_state("installing", "ffmpeg", 99, "Verifying and installing…",
                   background=background)
        # ffmpeg ONLY (1.7.3): ffprobe is optional, extracting it would
        # double the installed size for no feature.
        extract_ffmpeg_archive(archive, os.path.join(staging, "bin"))
        version = probe_binary(os.path.join(staging, "bin", _exe("ffmpeg")),
                               "ffmpeg")
        if not version:
            raise DepsError("Downloaded ffmpeg does not run on this "
                            "computer; keeping the previous copy.")
        if busy and busy():
            # Stage it; swap only when idle. Current copy untouched.
            pending = os.path.join(root, "pending")
            shutil.rmtree(pending, ignore_errors=True)
            os.replace(staging, pending)
            rec = {"version": version, "tag": offer.get("tag"),
                   "file": offer["file"], "sha256": offer.get("sha256"),
                   "staged_at": time.time()}
            _update_state(consent=True, declined_at=None,
                          pending_ffmpeg=rec)
            _set_state("ready", "ffmpeg", 100,
                       "ffmpeg %s downloaded in the background; it will "
                       "activate when the current download finishes."
                       % version, background=background)
            return dict(resolve_ffmpeg() or {}, pending=rec)
        _swap_in_ffmpeg(staging, offer, version)
    except Exception as e:
        shutil.rmtree(staging, ignore_errors=True)
        _set_state("error", "ffmpeg", 0, "", str(e),
                   background=background)
        raise DepsError(str(e)) if not isinstance(e, DepsError) else e
    finally:
        _silent_remove(archive)
    _set_state("done", "ffmpeg", 100, "ffmpeg %s installed." % version,
               background=background)
    return resolve_ffmpeg()


def install_ffprobe(offer=None, opener=None, background=False):
    """Explicit on-demand ffprobe (1.7.3): only when the user asks.

    No Tuneget feature needs ffprobe, so it is never installed by
    consent/auto-update. This downloads the same verified archive and
    extracts ONLY ffprobe into the managed bin folder, where it pairs
    with the resolved ffmpeg and survives managed ffmpeg updates.
    An ffprobe that already exists anywhere is reused, not duplicated."""
    resolved = resolve_ffmpeg()
    if resolved and resolved["ffprobe"]:
        return {"path": resolved["ffprobe"], "skipped": "already-present"}
    offer = offer or ffmpeg_install_offer()
    if not offer:
        raise DepsError(
            "No managed ffprobe build for %s. Install ffmpeg with your "
            "system package manager and Tuneget will pair its ffprobe."
            % platform_key())
    root = os.path.join(deps_root(), "ffmpeg")
    downloads = os.path.join(deps_root(), "downloads")
    os.makedirs(root, exist_ok=True)
    archive = os.path.join(downloads, offer["file"])
    staging = os.path.join(root, ".staging-probe-%d" % os.getpid())
    shutil.rmtree(staging, ignore_errors=True)
    _set_state("downloading", "ffprobe", 0,
               "Downloading ffprobe (~%d MB archive) from %s"
               % (round(offer["size"] / 1e6), offer["source"]),
               background=background, size=offer.get("size"))
    try:
        download_verified(
            offer["url"], archive, offer["sha256"], offer["size"],
            opener=opener,
            progress=lambda p: _set_state("downloading", "ffprobe", p,
                                          STATE["message"],
                                          background=background))
        extract_ffmpeg_archive(archive, os.path.join(staging, "bin"),
                               members=("ffprobe",))
        src = os.path.join(staging, "bin", _exe("ffprobe"))
        version = probe_binary(src, "ffprobe")
        if not version:
            raise DepsError("Downloaded ffprobe does not run on this "
                            "computer; nothing was installed.")
        dest_dir = managed_ffmpeg_dir()
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, _exe("ffprobe"))
        os.replace(src, dest)
    except Exception as e:
        _set_state("error", "ffprobe", 0, "", str(e),
                   background=background)
        raise DepsError(str(e)) if not isinstance(e, DepsError) else e
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        _silent_remove(archive)
    _update_state(ffprobe_optional=True)
    _set_state("done", "ffprobe", 100, "ffprobe %s installed." % version,
               background=background)
    return {"path": dest, "version": version, "source": "managed"}


def remove_managed_ffprobe():
    """Delete Tuneget's own managed ffprobe (current + rollback copy),
    freeing its space. A system/custom ffprobe is never touched.
    Returns bytes freed. Every feature keeps working on ffmpeg alone."""
    freed = 0
    for sub in ("current", "previous", "pending"):
        p = os.path.join(deps_root(), "ffmpeg", sub, "bin",
                         _exe("ffprobe"))
        try:
            freed += os.path.getsize(p)
            os.remove(p)
        except OSError:
            pass
    _update_state(ffprobe_optional=False)
    _probe_cache.clear()
    return freed


def yt_dlp_latest(opener=None):
    """Newest yt-dlp wheel on PyPI: {version,url,size,sha256,file}."""
    with _open(YT_DLP_PYPI_API, opener) as r:
        data = json.loads(r.read().decode("utf-8"))
    version = data["info"]["version"]
    for f in data.get("urls", []):
        if f["filename"].endswith(".whl"):
            return {"version": version, "url": f["url"], "size": f["size"],
                    "sha256": f["digests"]["sha256"],
                    "file": f["filename"], "source": YT_DLP_SOURCE_NAME}
    raise DepsError("No yt-dlp wheel found on PyPI.")


def external_yt_dlp():
    st = load_state().get("yt_dlp") or {}
    path = st.get("path")
    if path and os.path.isdir(os.path.join(path, "yt_dlp")):
        return st
    return None


def _bundled_yt_dlp_version():
    # 1.7.0: no bundled yt-dlp baseline any more. Kept as a seam so
    # status/tests can still ask; the answer is always None.
    return None


def _system_yt_dlp_package_dirs():
    """Where a user/system yt-dlp package (pip --user, pipx, apt,
    Homebrew, Windows per-user Python) would live -- deliberately NOT
    Tuneget's own environment, so the bundled baseline is never
    mistaken for a system copy. Under Snap confinement these host
    paths simply do not resolve, which is the honest gate."""
    home = os.path.expanduser("~")
    pats = []
    if sys.platform.startswith("win"):
        for base in (os.environ.get("APPDATA", ""),
                     os.environ.get("LOCALAPPDATA", "")):
            if base:
                pats += [os.path.join(base, "Python", "Python*",
                                      "site-packages"),
                         os.path.join(base, "Programs", "Python",
                                      "Python*", "Lib", "site-packages")]
    elif sys.platform == "darwin":
        pats += [os.path.join(home, "Library", "Python", "*",
                              "lib", "python", "site-packages"),
                 "/opt/homebrew/lib/python*/site-packages",
                 "/usr/local/lib/python*/site-packages"]
    else:
        pats += [os.path.join(home, ".local", "lib", "python*",
                              "site-packages"),
                 os.path.join(home, ".local", "pipx", "venvs", "yt-dlp",
                              "lib", "python*", "site-packages"),
                 "/usr/lib/python3/dist-packages",
                 "/usr/local/lib/python*/site-packages"]
    out = []
    for pat in pats:
        out += sorted(glob.glob(pat))
    return out


def system_yt_dlp():
    """An existing yt-dlp the user already has, or None.

    Returns {version, path, importable}: ``path`` is the package's
    parent folder when the package itself was found (Tuneget can put
    it on sys.path and really use it); a bare ``yt-dlp`` command whose
    package cannot be located is reported with importable=False --
    current enough to prevent a duplicate download, while the bundled
    library keeps serving downloads."""
    best = None
    for root in _system_yt_dlp_package_dirs():
        vfile = os.path.join(root, "yt_dlp", "version.py")
        try:
            with open(vfile, encoding="utf-8") as f:
                m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]",
                              f.read())
        except OSError:
            continue
        if m and (best is None or _version_tuple(m.group(1))
                  > _version_tuple(best["version"])):
            best = {"version": m.group(1), "path": root,
                    "importable": True, "source": "system"}
    exe = shutil.which("yt-dlp") or shutil.which("yt_dlp")
    if exe and os.path.isfile(exe):
        try:
            st = os.stat(exe)
            key = (os.path.abspath(exe), "yt-dlp", st.st_mtime, st.st_size)
        except OSError:
            key = None
        version = _probe_cache.get(key) if key else None
        if key and key not in _probe_cache:
            version = None
            try:
                r = subprocess.run([exe, "--version"], capture_output=True,
                                   text=True, timeout=15)
                m = re.search(r"(\d{4}\.\d{1,2}\.\d{1,2})",
                              (r.stdout or "") + (r.stderr or ""))
                if r.returncode == 0 and m:
                    version = m.group(1)
            except Exception:
                version = None
            _probe_cache[key] = version
        if version and (best is None or _version_tuple(version)
                        > _version_tuple(best["version"])):
            best = {"version": version, "path": exe,
                    "importable": False, "source": "system"}
    return best


def effective_yt_dlp(bundled_version=None):
    """The newest yt-dlp already available: user-managed, system, or
    the bundled baseline. {version, source, path, importable}."""
    if bundled_version is None:
        bundled_version = _bundled_yt_dlp_version()
    cands = []
    ext = external_yt_dlp()
    if ext:
        cands.append({"version": ext["version"], "source": "managed",
                      "path": ext["path"], "importable": True})
    sys_yd = system_yt_dlp()
    if sys_yd:
        cands.append(sys_yd)
    if bundled_version:
        cands.append({"version": bundled_version, "source": "bundled",
                      "path": None, "importable": True})
    # A yt-dlp installed into this very interpreter (pip --user next to
    # a pip-installed Tuneget) is an existing system copy too.
    try:
        import importlib.metadata as md
        import importlib.util as iu
        spec = iu.find_spec("yt_dlp")
        if spec and spec.origin:
            site = os.path.dirname(os.path.dirname(spec.origin))
            if not site.startswith(os.path.abspath(deps_root())):
                cands.append({"version": md.version("yt-dlp"),
                              "source": "system", "path": site,
                              "importable": True})
    except Exception:
        pass
    if not cands:
        return {"version": None, "source": None, "path": None,
                "importable": False}
    return max(cands, key=lambda c: _version_tuple(c["version"]))


ACTIVE_YT_DLP_SOURCE = None


def activate_external_yt_dlp():
    """Put the newest existing importable yt-dlp (user-managed or the
    user's own system package) first on sys.path -- call before
    importing yt_dlp. Only when it is actually newer than the bundled
    baseline; an equal/older copy is left alone. Returns its folder
    or None."""
    global ACTIVE_YT_DLP_SOURCE
    eff = effective_yt_dlp()
    if eff["importable"] and eff["path"] and \
            eff["source"] in ("managed", "system"):
        if eff["path"] not in sys.path:
            sys.path.insert(0, eff["path"])
        ACTIVE_YT_DLP_SOURCE = eff["source"]
        return eff["path"]
    # A system yt-dlp package importable by this interpreter as-is
    # (pip install yt-dlp next to Tuneget) also counts as existing.
    try:
        import importlib.util as iu
        if iu.find_spec("yt_dlp") is not None:
            ACTIVE_YT_DLP_SOURCE = "system"
            return None
    except Exception:
        pass
    ACTIVE_YT_DLP_SOURCE = None
    return None


def install_yt_dlp(info=None, opener=None, background=False):
    """Install the newest yt-dlp wheel into <deps>/python/yt-dlp-<version>
    -- but ONLY if every existing copy (managed, system, bundled) is
    older. A current existing yt-dlp is reused, never downloaded again.
    Verified against PyPI's SHA-256, import-tested in a subprocess;
    takes effect on the next Tuneget start, so a running download is
    never disturbed."""
    info = info or yt_dlp_latest(opener=opener)
    eff = effective_yt_dlp()
    if eff["version"] and _version_tuple(eff["version"]) \
            >= _version_tuple(info["version"]):
        return {"version": eff["version"], "source": eff["source"],
                "path": eff["path"], "skipped": "already-current"}
    root = os.path.join(deps_root(), "python")
    dest = os.path.join(root, "yt-dlp-" + info["version"])
    downloads = os.path.join(deps_root(), "downloads")
    wheel = os.path.join(downloads, info["file"])
    staging = dest + ".staging-%d" % os.getpid()
    shutil.rmtree(staging, ignore_errors=True)
    _set_state("downloading", "yt-dlp", 0,
               "Downloading yt-dlp %s (~%.1f MB) from %s"
               % (info["version"], info["size"] / 1e6, YT_DLP_SOURCE_NAME),
               background=background, size=info.get("size"))
    try:
        download_verified(info["url"], wheel, info["sha256"], info["size"],
                          opener=opener,
                          progress=lambda p: _set_state(
                              "downloading", "yt-dlp", p, STATE["message"],
                              background=background))
        extract_wheel(wheel, staging)
        # Import-test in a clean subprocess before trusting it.
        env = dict(os.environ, PYTHONPATH=staging)
        r = subprocess.run(
            [sys.executable, "-c",
             "import yt_dlp; print(yt_dlp.version.__version__)"],
            capture_output=True, text=True, timeout=60, env=env)
        if r.returncode != 0 or info["version"] not in r.stdout:
            raise DepsError("Downloaded yt-dlp failed its import test; "
                            "keeping the current copy.")
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(staging, dest)
    except Exception as e:
        shutil.rmtree(staging, ignore_errors=True)
        _set_state("error", "yt-dlp", 0, "", str(e),
                   background=background)
        raise DepsError(str(e)) if not isinstance(e, DepsError) else e
    finally:
        _silent_remove(wheel)
    record = {"version": info["version"], "path": dest,
              "installed_at": time.time()}
    _update_state(consent=True, declined_at=None, yt_dlp=record)
    _set_state("ready", "yt-dlp", 100,
               "yt-dlp %s downloaded in the background; active on next "
               "start." % info["version"], background=background)
    return record


def install_all(opener=None, busy=None, background=False,
                include_spotdl=False):
    """Consent action. Downloads ONLY what is missing or genuinely old:
    an existing current ffmpeg / yt-dlp is reused as-is (zero download),
    a pre-6.0 / stale-autobuild ffmpeg gets a managed copy (ffmpeg
    only, never ffprobe), and yt-dlp is fetched only when every
    existing copy is older than the newest wheel."""
    if not _op_lock.acquire(blocking=False):
        return {"skipped": "already-running"}
    try:
        result = {}
        apply_pending_ffmpeg(busy=busy)
        resolved = resolve_ffmpeg()
        pend = pending_ffmpeg()
        if pend:
            result["ffmpeg"] = dict(resolved or {}, pending=pend)
        elif not resolved:
            # No runnable ffmpeg anywhere. (A missing ffprobe alone
            # never downloads anything -- it is optional since 1.7.3.)
            result["ffmpeg"] = install_ffmpeg(opener=opener, busy=busy,
                                              background=background)
        elif ffmpeg_update_needed(resolved["version"]) or \
                (ffmpeg_version_key(resolved["version"]) or (0,))[0] == 2:
            # Genuinely old release, or an autobuild that may be stale:
            # compare with the newest build, download only if older.
            try:
                offer = ffmpeg_latest(opener=opener)
            except Exception:
                offer = None
            result["ffmpeg"] = (
                install_ffmpeg(offer, opener=opener, busy=busy,
                               background=background)
                if offer and ffmpeg_update_needed(resolved["version"],
                                                  offer)
                else resolved)
        else:
            result["ffmpeg"] = resolved  # existing + current: reuse
        try:
            result["yt_dlp"] = install_yt_dlp(opener=opener,
                                              background=background)
        except Exception:
            if not effective_yt_dlp()["version"]:
                raise
            result["yt_dlp"] = effective_yt_dlp()  # keep working copy
        # rich (terminal dashboard, ~2 MB) rides along with the general
        # consent; spotdl (~42 MB) only when Spotify consent was given
        # or it is already managed -- YouTube-only users never pay for it.
        try:
            result["rich"] = install_rich(opener=opener,
                                          background=background)
        except Exception as e:
            result["rich"] = {"error": str(e)}  # plain CLI still works
        if include_spotdl or load_state().get("spotdl_consent") or \
                os.path.isdir(managed_lib_site("spotdl")):
            result["spotdl"] = install_spotdl(opener=opener,
                                              background=background)
        _update_state(consent=True, declined_at=None,
                      last_update_summary={"available": [],
                                           "updated": []})
        if STATE["state"] not in ("ready", "error"):
            _set_state("done", "", 100,
                       "Dependencies ready — existing copies reused, "
                       "nothing extra downloaded.",
                       background=background)
        return result
    finally:
        _op_lock.release()


def decline(what="ffmpeg"):
    """User said 'later': remember it per dependency, never nag again;
    the fallback stays on. Installing later from Settings /
    `tg deps install` still works."""
    key = {"ffmpeg": "declined_at", "spotdl": "spotdl_declined_at",
           "rich": "rich_declined_at"}.get(what, "declined_at")
    _update_state(**{key: time.time()})


def set_auto_update(enabled):
    _update_state(auto_update=bool(enabled))


def check_interval_hours(state=None):
    st = load_state() if state is None else state
    try:
        hours = int(st.get("check_interval_hours", 24))
    except (TypeError, ValueError):
        hours = 24
    return hours if hours in CHECK_INTERVAL_CHOICES_HOURS else 24


def check_interval_seconds(state=None):
    return check_interval_hours(state) * 3600


def set_update_settings(auto_update=None, check_interval_hours_value=None,
                        notify_updates=None, background_checker=None):
    """Persist dependency update preferences (Settings > Dependencies)."""
    kw = {}
    if auto_update is not None:
        kw["auto_update"] = bool(auto_update)
    if check_interval_hours_value is not None:
        hours = int(check_interval_hours_value)
        if hours not in CHECK_INTERVAL_CHOICES_HOURS:
            raise DepsError("Check interval must be one of: %s hours"
                            % ", ".join(str(h) for h in
                                        CHECK_INTERVAL_CHOICES_HOURS))
        kw["check_interval_hours"] = hours
    if notify_updates is not None:
        kw["notify_updates"] = bool(notify_updates)
    if background_checker is not None:
        kw["background_checker"] = bool(background_checker)
    if kw:
        _update_state(**kw)
    return load_state()


def set_custom_ffmpeg(path):
    path = os.path.abspath(os.path.expanduser((path or "").strip()))
    version = probe_binary(path, "ffmpeg")
    if not version:
        raise DepsError("That file does not run as ffmpeg: %s" % path)
    _update_state(custom_ffmpeg=path)
    return {"path": path, "version": version, "source": "custom"}


# --------------------------------------------------------------------------
# Update checks + automatic updates
# --------------------------------------------------------------------------
def ffmpeg_latest(opener=None):
    """Latest yt-dlp/FFmpeg-Builds release asset for this platform."""
    suffix = _FFMPEG_ASSET_SUFFIX.get(platform_key())
    if not suffix:
        return None
    with _open(FFMPEG_LATEST_API, opener) as r:
        data = json.loads(r.read().decode("utf-8"))
    for a in data.get("assets", []):
        if a["name"].endswith(suffix):
            digest = (a.get("digest") or "").replace("sha256:", "")
            if not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                return None  # never install an unverifiable archive
            return {"url": a["browser_download_url"], "file": a["name"],
                    "size": a["size"], "sha256": digest,
                    "tag": data.get("tag_name"),
                    "source": FFMPEG_SOURCE_NAME,
                    "dest": managed_ffmpeg_dir(), "platform": platform_key()}
    return None


def check_updates(opener=None, background=False):
    """Ask the sources what is newest. Downloads nothing.

    Compared against what the user already has (system / managed /
    bundled), so a current existing copy reports up-to-date and never
    triggers a duplicate download."""
    st = load_state()
    _set_state("checking", "", 0, "Checking for dependency updates…",
               background=background)
    out = {"checked_at": time.time(), "ffmpeg": None, "yt_dlp": None}
    try:
        latest = ffmpeg_latest(opener=opener)
        installed_tag = (st.get("ffmpeg") or {}).get("tag")
        resolved = resolve_ffmpeg()
        pend = pending_ffmpeg()
        if latest:
            if pend:
                available, reason = False, "already downloaded, ready"
            elif not resolved:
                available, reason = False, "not installed"
            elif resolved["source"] == "managed" and installed_tag:
                # The rolling "latest" release has no version in its
                # asset name, so compare the verified archive digest:
                # same digest = same build = never download it again.
                installed_sha = (st.get("ffmpeg") or {}).get("sha256")
                if installed_sha and latest.get("sha256"):
                    available = installed_sha.lower() \
                        != latest["sha256"].lower()
                else:
                    available = latest["tag"] != installed_tag
                reason = "managed copy" if available else "up to date"
            else:  # ffprobe is optional: never an update reason
                available = ffmpeg_update_needed(resolved["version"],
                                                 latest)
                reason = ("existing copy is old" if available
                          else "existing copy is current — reused")
            out["ffmpeg"] = {
                "latest_tag": latest["tag"],
                "latest_version": _offer_ffmpeg_version(latest),
                "installed_tag": installed_tag,
                "current_version": resolved["version"] if resolved
                else None,
                "current_source": resolved["source"] if resolved else None,
                "update_available": bool(available),
                "reason": reason, "offer": latest}
    except Exception as e:
        out["ffmpeg"] = {"error": str(e)}
    try:
        latest = yt_dlp_latest(opener=opener)
        eff = effective_yt_dlp()
        out["yt_dlp"] = {
            "latest": latest["version"], "installed": eff["version"],
            "current_source": eff["source"],
            "update_available": bool(
                not eff["version"]
                or _version_tuple(latest["version"])
                > _version_tuple(eff["version"])),
            "reason": ("existing copy is current — reused"
                       if eff["version"] and _version_tuple(
                           eff["version"])
                       >= _version_tuple(latest["version"])
                       else "newer wheel available"),
            "offer": latest}
    except Exception as e:
        out["yt_dlp"] = {"error": str(e)}
    for name, resolver in (("spotdl", resolve_spotdl),
                           ("rich", resolve_rich)):
        try:
            latest = pypi_latest(name, opener=opener)
            cur = resolver()
            cur_v = cur["version"] if cur else None
            out[name] = {
                "latest": latest, "installed": cur_v,
                "current_source": cur["source"] if cur else None,
                "update_available": bool(
                    cur_v and _version_tuple(latest)
                    > _version_tuple(cur_v)),
                "reason": ("not installed" if not cur_v else
                           "existing copy is current — reused"
                           if _version_tuple(cur_v)
                           >= _version_tuple(latest)
                           else "newer version available"),
                "offer": {"version": latest}}
        except Exception as e:
            out[name] = {"error": str(e)}
    summary = {k: {"update_available": bool((out.get(k) or {}).get(
        "update_available")), "reason": (out.get(k) or {}).get("reason"),
        "error": (out.get(k) or {}).get("error")}
        for k in ("ffmpeg", "yt_dlp", "spotdl", "rich")}
    _update_state(last_check=out["checked_at"], last_check_result=summary)
    if STATE["state"] == "checking":
        _set_state("idle", "", 0, "", background=background)
    return out


def update_all(opener=None, busy=None, auto=False, background=False):
    """Apply available updates without ever blocking or disturbing work.

    Downloads/staging proceed even while a video download is running;
    only the ffmpeg swap waits for an idle moment (yt-dlp activates on
    next start). A current existing copy is never re-downloaded; a
    genuinely old system ffmpeg is updated via a managed copy (the
    system copy itself is never modified). ``auto=True`` additionally
    requires first consent + auto-update enabled; a manual call is the
    user's explicit request."""
    if auto:
        st = load_state()
        if not st.get("consent") or st.get("auto_update") is False:
            return {"skipped": "no-consent-or-auto-update-off"}
    if not _op_lock.acquire(blocking=False):
        return {"skipped": "already-running"}
    try:
        apply_pending_ffmpeg(busy=busy)
        checks = check_updates(opener=opener, background=background)
        done, errors = {}, {}
        ff = checks.get("ffmpeg") or {}
        if ff.get("update_available") and ff.get("offer"):
            installed_at = (load_state().get("ffmpeg") or {}).get(
                "installed_at") or 0
            managed = ff.get("current_source") == "managed"
            if auto and managed and \
                    time.time() - installed_at \
                    < FFMPEG_AUTO_UPDATE_INTERVAL:
                done["ffmpeg"] = {"skipped":
                                  "monthly auto-update cadence"}
            else:
                try:
                    done["ffmpeg"] = install_ffmpeg(
                        ff["offer"], opener=opener, busy=busy,
                        background=background)
                except Exception as e:
                    errors["ffmpeg"] = str(e)  # current copy keeps working
        yd = checks.get("yt_dlp") or {}
        if yd.get("update_available") and yd.get("offer"):
            try:
                done["yt_dlp"] = install_yt_dlp(
                    yd["offer"], opener=opener, background=background)
            except Exception as e:
                errors["yt_dlp"] = str(e)
        # spotdl/rich: update a managed copy (or one the user consented
        # to) in the background; never first-install silently, and a
        # current system copy is reused, never duplicated. The swap is
        # atomic and spotdl runs in a subprocess, so a running Spotify
        # download keeps the old tree until it finishes.
        st_now = load_state()
        for name, installer in (("spotdl", install_spotdl),
                                ("rich", install_rich)):
            info = checks.get(name) or {}
            managed = os.path.isdir(managed_lib_site(name))
            consented = bool(st_now.get(name + "_consent")) or managed
            if auto and not consented:
                continue
            if info.get("update_available") and info.get("offer"):
                if auto and not managed and \
                        info.get("current_source") == "system":
                    continue  # user's own copy; leave it to them
                try:
                    done[name] = installer(
                        info["offer"]["version"], opener=opener,
                        background=background)
                except Exception as e:
                    errors[name] = str(e)  # previous copy keeps working
        if errors and STATE["state"] != "error":
            _set_state("error", "", 0, "",
                       "; ".join("%s: %s" % kv for kv in errors.items()),
                       background=background)
        elif not done and STATE["state"] in ("idle", "checking"):
            _set_state("done", "", 100,
                       "Dependencies are up to date — existing copies "
                       "reused, nothing downloaded.",
                       background=background)
        return {"checked": checks, "updated": done, "errors": errors}
    finally:
        _op_lock.release()


def _pending_watcher(busy):
    """Background: apply a staged ffmpeg update once nothing is using
    the current copy. Never blocks the UI or a download."""
    while pending_ffmpeg():
        if not (busy and busy()):
            apply_pending_ffmpeg(busy=busy)
            return
        time.sleep(5)


def maybe_auto_update_async(busy=None):
    """Background auto-update: only after first consent, only if enabled,
    check at most once per CHECK_INTERVAL. Checking/downloading/staging
    run in a daemon thread while the app and downloads keep working;
    the swap waits for an idle moment. A previously staged update is
    applied as soon as the app is idle, even between daily checks."""
    st = load_state()
    if pending_ffmpeg():
        t = threading.Thread(target=_pending_watcher, args=(busy,),
                             daemon=True, name="deps-pending-apply")
        t.start()
        return t
    if not st.get("consent") or st.get("auto_update") is False:
        return None
    interval = check_interval_seconds(st)
    if not interval or time.time() - (st.get("last_check") or 0) < interval:
        return None

    def work():
        try:
            update_all(busy=busy, auto=True, background=True)
            _pending_watcher(busy)
        except Exception:
            pass  # silent: the current copies keep working

    t = threading.Thread(target=work, daemon=True, name="deps-auto-update")
    t.start()
    return t


# --------------------------------------------------------------------------
# Status for UI / CLI / doctor
# --------------------------------------------------------------------------
def status(bundled_yt_dlp=None, spotdl_version=None):
    # spotdl_version/bundled_yt_dlp kept for call compatibility; since
    # 1.7.0 neither is bundled, so both resolve from the user's machine.
    if bundled_yt_dlp is None:
        bundled_yt_dlp = _bundled_yt_dlp_version()
    st = load_state()
    resolved = resolve_ffmpeg()
    pend = pending_ffmpeg()
    # Offer a download only when ffmpeg itself is missing. A current
    # existing copy -- with or without ffprobe -- gets no offer and no
    # prompt (ffprobe is optional since 1.7.3).
    offer = (ffmpeg_install_offer()
             if not resolved and not pend else None)
    ext = external_yt_dlp()
    eff = effective_yt_dlp(bundled_yt_dlp)
    sp = resolve_spotdl()
    rc = resolve_rich()
    py = resolve_python()
    return {
        "root": deps_root(),
        "platform": platform_key(),
        "consent": bool(st.get("consent")),
        "declined": bool(st.get("declined_at")),
        "auto_update": st.get("auto_update") is not False,
        "check_interval_hours": check_interval_hours(st),
        "notify_updates": st.get("notify_updates") is not False,
        "background_checker": st.get("background_checker") is not False,
        "last_check": st.get("last_check"),
        "last_check_result": st.get("last_check_result"),
        "install_state": dict(STATE),
        # First-run prompt only when ffmpeg or yt-dlp is missing and
        # the user has not declined. An existing working
        # copy never prompts. spotdl has its own first-Spotify-use
        # consent (spotdl.needs_consent) so YouTube-only users are
        # never asked to download it.
        "needs_consent": bool((offer or not eff["version"])
                              and not st.get("declined_at")),
        "python": py,
        "ffmpeg": {
            "found": bool(resolved),
            "path": resolved["path"] if resolved else None,
            "ffprobe": resolved["ffprobe"] if resolved else None,
            "ffprobe_missing": bool(resolved and not resolved["ffprobe"]),
            "ffprobe_optional": True,
            "ffprobe_managed": bool(
                resolved and resolved["ffprobe"] and os.path.abspath(
                    resolved["ffprobe"]).startswith(
                        os.path.abspath(managed_ffmpeg_dir()) + os.sep)),
            "ffprobe_size": (os.path.getsize(resolved["ffprobe"])
                             if resolved and resolved["ffprobe"]
                             and os.path.isfile(resolved["ffprobe"])
                             else None),
            "version": resolved["version"] if resolved else None,
            "source": resolved["source"] if resolved else None,
            "managed": bool(resolved and resolved["source"] == "managed"),
            "pending_version": pend.get("version") if pend else None,
            "install_offer": offer,
            "system_hint": ("brew install ffmpeg"
                            if platform_key().startswith("darwin")
                            else "sudo apt install ffmpeg · "
                                 "winget install ffmpeg"),
            "snap_note": bool(os.environ.get("SNAP_USER_DATA")
                              or os.environ.get("SNAP")),
            "snap": bool(os.environ.get("SNAP_USER_DATA")
                         or os.environ.get("SNAP")),
        },
        "yt_dlp": {
            "bundled_version": None,
            "bundled": False,
            "found": bool(eff["version"]),
            "external_version": ext["version"] if ext else None,
            "external_path": ext["path"] if ext else None,
            "effective_version": eff["version"],
            "effective_source": eff["source"],
            "effective_path": eff["path"],
            "version": eff["version"],
            "source": YT_DLP_SOURCE_NAME,
            "note": ("Not bundled. Existing copy reused; updates from "
                     "PyPI in the background."
                     if eff["version"] else
                     "Not bundled and not installed yet — install it "
                     "for your user (~3 MB from PyPI) to use YouTube."),
        },
        "spotdl": {
            "version": sp["version"] if sp else None,
            "found": bool(sp and sp.get("working")),
            "working": bool(sp and sp.get("working")),
            "source": sp["source"] if sp else None,
            "path": sp["path"] if sp else None,
            "python": sp.get("python") if sp else None,
            "bundled": False,
            "consent": bool(st.get("spotdl_consent")),
            "declined": bool(st.get("spotdl_declined_at")),
            "needs_consent": bool(
                not (sp and sp.get("working"))
                and not st.get("spotdl_declined_at")),
            "install_offer": (None if sp and sp.get("working")
                              else spotdl_install_offer()),
            "note": ("Not bundled. " + {
                "managed": "User-managed copy, auto-updated from PyPI.",
                "system": "Your existing spotdl — reused, never "
                          "downloaded again.",
                "custom": "Your chosen spotdl path.",
                "env": "From TUNEGET_SPOTDL.",
            }.get(sp["source"], "") if sp and sp.get("working") else
                "Not bundled and not installed yet — Spotify needs it; "
                "install it for your user (~42 MB from PyPI) on first "
                "Spotify use, or from Settings."),
        },
        "rich": {
            "version": rc["version"] if rc else None,
            "found": bool(rc),
            "source": rc["source"] if rc else None,
            "path": rc["path"] if rc else None,
            "bundled": False,
            "note": ("Not bundled. Terminal dashboard library; "
                     + ("user-managed, auto-updated."
                        if rc and rc["source"] == "managed" else
                        "your existing copy — reused." if rc else
                        "not installed — the CLI stays plain text.")),
        },
    }


# --------------------------------------------------------------------------
# External Python libraries: spotdl (Spotify) and rich (terminal dashboard)
# --------------------------------------------------------------------------
# Since 1.7.0 NOTHING heavy is bundled: no ffmpeg, no yt-dlp baseline, no
# spotdl, no rich. The only bundled library left is pywebview (~1.8 MB with
# bottle/proxy_tools) because it IS the desktop window that shows the
# consent dialog itself, and its GTK/WebKit backend must match the system.
#
# spotdl runs in its own subprocess (tuneget/spotdl_worker.py) under a real
# Python interpreter, importing from a user-managed folder
# (<deps>/spotdl/current/site-packages). Isolation means: its native tree
# (curl_cffi, rapidfuzz, pydantic-core, ...) never pollutes Tuneget's
# imports, an update can swap atomically while Tuneget keeps running, and
# a broken spotdl can never take YouTube/local features down with it.
# rich is pure Python, so its managed folder is simply put on sys.path
# when the terminal dashboard starts; without it the CLI stays plain.
#
# Installs use pip (the interpreter's own pip if present, otherwise a
# pinned, SHA-256-verified pip wheel downloaded from PyPI -- that is also
# how the Windows .exe, which has no Python of its own, bootstraps after
# downloading the official python.org embeddable runtime, pinned + hashed).
# Wheels are downloaded first, EVERY wheel is verified against the SHA-256
# digest PyPI publishes for that exact file, and only then installed with
# --no-index from the verified local wheels into staging. The staging tree
# is pruned (spotdl's web UI / Pillow / pymongo / redis / fastapi are not
# needed), health-tested by actually importing it in a subprocess, and
# swapped in atomically with the previous tree kept for rollback.
PINNED_SPOTDL = "4.6.0"
PINNED_RICH = "13.9.4"
SPOTDL_DOWNLOAD_SIZE = 42_000_000   # measured wheel closure, linux-x64
SPOTDL_INSTALLED_SIZE = 86_000_000  # pruned+stripped tree, measured
RICH_DOWNLOAD_SIZE = 1_700_000
RICH_INSTALLED_SIZE = 6_000_000
PYPI_API = "https://pypi.org/pypi/%s/%s/json"
PYPI_LATEST_API = "https://pypi.org/pypi/%s/json"
PIP_WHEEL = {
    "version": "26.3.1", "file": "pip-26.3.1-py3-none-any.whl",
    "size": 1951159,
    "sha256": "5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb",
    "url": "https://files.pythonhosted.org/packages/81/58/"
           "267b69da183283de67d6f1567dca30b7725f556a5a96451a096e426097e4/"
           "pip-26.3.1-py3-none-any.whl",
}
# Windows .exe users may have no Python at all. Only then, and only after
# consent, Tuneget downloads the official embeddable runtime (pinned).
PYTHON_EMBED_WIN = {
    "version": "3.12.10", "file": "python-3.12.10-embed-amd64.zip",
    "size": 11133606,
    "sha256": "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3",
    "url": "https://www.python.org/ftp/python/3.12.10/"
           "python-3.12.10-embed-amd64.zip",
    "source": "python.org",
}
MIN_PYTHON = (3, 11)  # spotdl 4.6 requires >=3.11,<3.16
# Wheels spotdl declares but Tuneget never uses (its web UI stack).
# They are downloaded by pip's resolver, verified, then NOT installed.
_DROP_WHEELS = {"pillow", "pymongo", "redis", "fastapi", "starlette",
                "uvicorn", "datastar-py", "python-multipart", "jinja2",
                "anyio", "h11", "opentelemetry-api", "opentelemetry-sdk",
                "annotated-doc", "markupsafe"}
_py_probe_cache = {}
_lib_probe_cache = {}


class MissingDep(DepsError):
    """A needed external dependency is not installed (yet). The message
    tells the user exactly how to fix it; nothing was downloaded."""

    def __init__(self, what, message):
        super().__init__(message)
        self.what = what


def _norm_dist(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _probe_python(path):
    """Version tuple of a real Python interpreter, or None."""
    if not path or not os.path.isfile(path):
        return None
    try:
        st = os.stat(path)
        key = (os.path.abspath(path), st.st_mtime, st.st_size)
    except OSError:
        return None
    if key in _py_probe_cache:
        return _py_probe_cache[key]
    version = None
    try:
        r = subprocess.run(
            [path, "-c",
             "import sys;print('.'.join(map(str,sys.version_info[:3])))"],
            capture_output=True, text=True, timeout=20)
        m = re.search(r"(\d+)\.(\d+)\.(\d+)", r.stdout or "")
        if r.returncode == 0 and m:
            version = tuple(int(x) for x in m.groups())
    except Exception:
        version = None
    _py_probe_cache[key] = version
    return version


def managed_python_path():
    return os.path.join(deps_root(), "python-runtime",
                        _exe("python"))


def python_candidates():
    """[(path, source)] -- env / user-picked first (they win outright)."""
    st = load_state()
    out = []
    if os.environ.get("TUNEGET_PYTHON"):
        out.append((os.environ["TUNEGET_PYTHON"], "env"))
    if st.get("custom_python"):
        out.append((st["custom_python"], "custom"))
    # Our own interpreter, when it is a real Python (Snap/Debian/pip
    # installs) -- not the frozen Windows .exe.
    if not getattr(sys, "frozen", False) and \
            "python" in os.path.basename(sys.executable or "").lower():
        out.append((sys.executable, "self"))
    out.append((managed_python_path(), "managed"))
    for name in ("python3.13", "python3.12", "python3.11", "python3",
                 "python"):
        found = shutil.which(name)
        if found:
            out.append((found, "system"))
    if sys.platform.startswith("win"):
        for base in (os.environ.get("LOCALAPPDATA", ""),
                     os.environ.get("ProgramFiles", "")):
            if base:
                out += [(p, "system") for p in sorted(glob.glob(
                    os.path.join(base, "Programs", "Python", "Python3*",
                                 "python.exe")))]
                out += [(p, "system") for p in sorted(glob.glob(
                    os.path.join(base, "Python3*", "python.exe")))]
    elif sys.platform == "darwin":
        out += [(p, "system") for p in ("/opt/homebrew/bin/python3",
                                        "/usr/local/bin/python3",
                                        "/usr/bin/python3")]
    else:
        out += [(p, "system") for p in ("/usr/bin/python3",
                                        "/usr/local/bin/python3")]
    seen, uniq = set(), []
    for path, source in out:
        key = os.path.normcase(os.path.abspath(path)) if path else path
        if key not in seen:
            seen.add(key)
            uniq.append((path, source))
    return uniq


def resolve_python(min_version=MIN_PYTHON):
    """Newest usable Python >= min_version, or None. env/custom win."""
    runnable = []
    for path, source in python_candidates():
        version = _probe_python(path)
        if not version or version[:2] < min_version:
            continue
        if source in ("env", "custom"):
            return {"path": path, "version": ".".join(map(str, version)),
                    "source": source}
        runnable.append((version, 1 if source == "self" else 0,
                         path, source))
    if not runnable:
        return None
    version, _self, path, source = max(runnable)
    return {"path": path, "version": ".".join(map(str, version)),
            "source": source}


def python_install_offer():
    """Managed Python runtime offer (Windows .exe without Python only)."""
    if not sys.platform.startswith("win"):
        return None
    return dict(PYTHON_EMBED_WIN,
                dest=os.path.join(deps_root(), "python-runtime"))


def install_python_runtime(opener=None, background=False):
    """Download the pinned python.org embeddable runtime (Windows)."""
    offer = python_install_offer()
    if not offer:
        raise DepsError("No managed Python runtime for this platform; "
                        "install Python 3.11+ and Tuneget will find it.")
    dest = offer["dest"]
    archive = os.path.join(deps_root(), "downloads", offer["file"])
    staging = dest + ".staging-%d" % os.getpid()
    shutil.rmtree(staging, ignore_errors=True)
    _set_state("downloading", "python", 0,
               "Downloading Python %s (~%d MB) from python.org"
               % (offer["version"], round(offer["size"] / 1e6)),
               background=background, size=offer["size"])
    try:
        download_verified(offer["url"], archive, offer["sha256"],
                          offer["size"], opener=opener,
                          progress=lambda p: _set_state(
                              "downloading", "python", p, STATE["message"],
                              background=background))
        os.makedirs(staging, exist_ok=True)
        root = os.path.abspath(staging)
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                name = _safe_member_name(info.filename)
                if not name or info.is_dir():
                    continue
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    continue
                target = os.path.abspath(os.path.join(root, name))
                if not target.startswith(root + os.sep):
                    raise DepsError("Unsafe path in Python archive.")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        exe = os.path.join(staging, "python.exe")
        if not _probe_python(exe):
            raise DepsError("Downloaded Python does not run here.")
        previous = dest + ".previous"
        shutil.rmtree(previous, ignore_errors=True)
        if os.path.isdir(dest):
            os.replace(dest, previous)
        try:
            os.replace(staging, dest)
        except Exception:
            if os.path.isdir(previous):
                os.replace(previous, dest)
            raise
    except Exception as e:
        shutil.rmtree(staging, ignore_errors=True)
        _set_state("error", "python", 0, "", str(e), background=background)
        raise DepsError(str(e)) if not isinstance(e, DepsError) else e
    finally:
        _silent_remove(archive)
    return resolve_python()


def _ensure_python(opener=None, background=False):
    py = resolve_python()
    if py:
        return py
    if python_install_offer():
        return install_python_runtime(opener=opener, background=background)
    raise DepsError(
        "Python 3.11+ was not found, and spotdl needs it. Install Python "
        "(python.org / your package manager), or point Tuneget at one "
        "with TUNEGET_PYTHON=/path/to/python, then retry.")


def _dist_version(site_dir, dist):
    """Version of an installed distribution from its .dist-info folder."""
    if not site_dir or not os.path.isdir(site_dir):
        return None
    want = _norm_dist(dist)
    for name in os.listdir(site_dir):
        if name.endswith(".dist-info"):
            base = name[:-len(".dist-info")]
            dname, _, version = base.rpartition("-")
            if _norm_dist(dname) == want and version:
                return version
    return None


def _system_package_dirs():
    return _system_yt_dlp_package_dirs()


def _probe_lib(python, site_dir, dist, force=False):
    """Actually import <dist> under <python> (from <site_dir> if given);
    return its version or None. Cached by path+mtime."""
    if not python:
        return None
    marker = os.path.join(site_dir, dist.replace("-", "_"),
                          "__init__.py") if site_dir else python
    try:
        st = os.stat(marker)
        key = (python, site_dir, dist, st.st_mtime, st.st_size)
    except OSError:
        key = (python, site_dir, dist, None, None)
    if not force and key in _lib_probe_cache:
        return _lib_probe_cache[key]
    code = ("import sys;"
            + ("sys.path.insert(0,%r);" % site_dir if site_dir else "")
            + "import importlib.metadata as md;"
              "import %s;print(md.version(%r))"
            % (dist.replace("-", "_"), dist))
    version = None
    try:
        r = subprocess.run([python, "-c", code], capture_output=True,
                           text=True, timeout=60)
        if r.returncode == 0 and r.stdout.strip():
            version = r.stdout.strip().splitlines()[-1].strip()
    except Exception:
        version = None
    _lib_probe_cache[key] = version
    return version


def managed_lib_site(name):
    return os.path.join(deps_root(), name, "current", "site-packages")


def _shebang_python(exe):
    try:
        with open(exe, "rb") as f:
            first = f.readline().decode("utf-8", "replace").strip()
    except OSError:
        return None
    if first.startswith("#!"):
        parts = first[2:].strip().split()
        if parts:
            interp = parts[-1] if os.path.basename(parts[0]) == "env" \
                and len(parts) > 1 else parts[0]
            if os.path.sep not in interp:
                interp = shutil.which(interp) or interp
            if os.path.isfile(interp):
                return interp
    return None


def _python_for_site_dir(site_dir):
    """Interpreter matching a .../python3.12/site-packages folder."""
    m = re.search(r"python(\d+)\.(\d+)", site_dir or "")
    if m:
        for cand in ("python%s.%s" % m.groups(),):
            found = shutil.which(cand) or (
                "/usr/bin/" + cand if os.path.isfile("/usr/bin/" + cand)
                else None)
            if found:
                return found
    py = resolve_python()
    return py["path"] if py else None


def system_spotdl():
    """An existing user spotdl that actually imports, or None.

    Probes the `spotdl` command (via its shebang interpreter), a pipx
    venv, and user/system site-packages. Existence is not enough."""
    cands = []
    exe = shutil.which("spotdl")
    if exe and os.path.isfile(exe):
        interp = _shebang_python(exe) or _python_for_site_dir("")
        if interp:
            cands.append((interp, None, exe))
    home = os.path.expanduser("~")
    for site in sorted(glob.glob(os.path.join(
            home, ".local", "pipx", "venvs", "spotdl", "lib", "python*",
            "site-packages"))):
        venv_py = os.path.join(home, ".local", "pipx", "venvs", "spotdl",
                               "bin", "python")
        cands.append((venv_py if os.path.isfile(venv_py)
                      else _python_for_site_dir(site), site, site))
    for site in _system_package_dirs():
        if _dist_version(site, "spotdl"):
            cands.append((_python_for_site_dir(site), site, site))
    best = None
    for python, site, path in cands:
        if not python or (_probe_python(python) or (0,))[:2] < MIN_PYTHON:
            continue
        version = _probe_lib(python, site, "spotdl")
        if version and (best is None or _version_tuple(version)
                        > _version_tuple(best["version"])):
            best = {"version": version, "source": "system", "path": path,
                    "site_packages": site, "python": python,
                    "working": True}
    return best


def resolve_spotdl():
    """The spotdl Tuneget will use, or None.

    TUNEGET_SPOTDL / a user-picked path wins outright. Otherwise the
    newest working copy (user-managed vs the user's own system copy)
    wins; ties prefer the system copy. A copy only counts if it really
    imports under its interpreter."""
    st = load_state()
    chosen = os.environ.get("TUNEGET_SPOTDL") or st.get("custom_spotdl")
    if chosen:
        source = "env" if os.environ.get("TUNEGET_SPOTDL") else "custom"
        if os.path.isdir(chosen):  # a site-packages folder
            python = _python_for_site_dir(chosen)
            version = _probe_lib(python, chosen, "spotdl")
            return {"version": version, "source": source, "path": chosen,
                    "site_packages": chosen, "python": python,
                    "working": bool(version)}
        python = _shebang_python(chosen) or _python_for_site_dir("")
        version = _probe_lib(python, None, "spotdl") if python else None
        return {"version": version, "source": source, "path": chosen,
                "site_packages": None, "python": python,
                "working": bool(version)}
    cands = []
    site = managed_lib_site("spotdl")
    rec = st.get("spotdl") or {}
    if os.path.isdir(os.path.join(site, "spotdl")):
        python = rec.get("python")
        if not python or not os.path.isfile(python):
            py = resolve_python()
            python = py["path"] if py else None
        version = _probe_lib(python, site, "spotdl") if python else None
        if version:
            cands.append({"version": version, "source": "managed",
                          "path": site, "site_packages": site,
                          "python": python, "working": True})
    sys_sp = system_spotdl()
    if sys_sp:
        cands.append(sys_sp)
    if not cands:
        return None
    return max(cands, key=lambda c: (_version_tuple(c["version"]),
                                     1 if c["source"] == "system" else 0))


def spotdl_install_offer():
    py = resolve_python()
    return {"name": "spotdl", "version": PINNED_SPOTDL,
            "size": SPOTDL_DOWNLOAD_SIZE,
            "installed_size": SPOTDL_INSTALLED_SIZE,
            "source": "PyPI (spotdl)", "dest": managed_lib_site("spotdl"),
            "python": py["path"] if py else None,
            "python_offer": None if py else python_install_offer()}


def resolve_rich():
    """Newest rich: user-managed folder vs a system copy importable by
    this interpreter. Ties prefer the system copy."""
    cands = []
    site = managed_lib_site("rich")
    version = _dist_version(site, "rich")
    if version and os.path.isdir(os.path.join(site, "rich")) and \
            _probe_lib(sys.executable, site, "rich") == version:
        cands.append({"version": version, "source": "managed",
                      "path": site, "site_packages": site,
                      "working": True})
    try:
        import importlib.metadata as md
        import importlib.util as iu
        spec = iu.find_spec("rich")
        if spec and spec.origin and managed_lib_site("rich") not in \
                (spec.origin or ""):
            cands.append({"version": md.version("rich"),
                          "source": "system",
                          "path": os.path.dirname(os.path.dirname(
                              spec.origin)),
                          "site_packages": None, "working": True})
    except Exception:
        pass
    if not cands:
        return None
    return max(cands, key=lambda c: (_version_tuple(c["version"]),
                                     1 if c["source"] == "system" else 0))


def activate_rich():
    """Put the managed rich on sys.path if it is the newest copy.
    Returns True when `import rich` will work. Never downloads."""
    try:
        import importlib.util as iu
        if iu.find_spec("rich") is not None:
            return True
    except Exception:
        pass
    site = managed_lib_site("rich")
    if os.path.isdir(os.path.join(site, "rich")):
        if site not in sys.path:
            sys.path.insert(0, site)
        try:
            import importlib
            importlib.invalidate_caches()
            return importlib.util.find_spec("rich") is not None
        except Exception:
            return False
    return False


def _pip_command(python, opener=None, background=False):
    """A pip invocation for <python>: its own pip if it has one, else a
    pinned SHA-256-verified pip wheel run from the deps folder."""
    try:
        r = subprocess.run([python, "-m", "pip", "--version"],
                           capture_output=True, text=True, timeout=30)
        if r.returncode == 0 and "pip" in (r.stdout or ""):
            return [python, "-m", "pip"]
    except Exception:
        pass
    wheel = os.path.join(deps_root(), "downloads", PIP_WHEEL["file"])
    ok = os.path.isfile(wheel)
    if ok:
        h = hashlib.sha256()
        with open(wheel, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 256), b""):
                h.update(chunk)
        ok = h.hexdigest() == PIP_WHEEL["sha256"]
    if not ok:
        _set_state("downloading", "pip", 0,
                   "Downloading pip (~2 MB) from PyPI to install "
                   "libraries for your user", background=background,
                   size=PIP_WHEEL["size"])
        download_verified(PIP_WHEEL["url"], wheel, PIP_WHEEL["sha256"],
                          PIP_WHEEL["size"], opener=opener)
    bootstrap = ("import sys;sys.path.insert(0,%r);"
                 "from pip._internal.cli.main import main;"
                 "sys.exit(main(sys.argv[1:]))" % wheel)
    return [python, "-c", bootstrap]


def _pypi_file_digest(dist, version, filename, opener=None):
    last = None
    for attempt in range(3):
        try:
            with _open(PYPI_API % (dist, version), opener) as r:
                data = json.loads(r.read().decode("utf-8"))
            break
        except Exception as e:  # one flaky request must not fail the install
            last = e
            if attempt < 2:
                time.sleep(1 + attempt)
    else:
        raise DepsError("Could not reach PyPI to verify %s: %s"
                        % (filename, last))
    for f in data.get("urls", []):
        if f["filename"] == filename:
            return f["digests"]["sha256"], f["size"]
    return None, None


def _pip_error(output):
    """The useful lines of a pip failure, not just its tail."""
    lines = [ln.strip() for ln in (output or "").splitlines() if ln.strip()]
    picked = [ln for ln in lines if any(k in ln for k in
              ("ERROR", "error:", "Failed", "Could not", "No matching",
               "requires", "Connection", "timed out", "403", "404"))]
    text = "\n".join(picked[-6:] or lines[-6:])
    return text[:900] or "pip failed with no output"


def _verify_wheels(wheel_dir, opener=None, progress=None):
    """Verify EVERY downloaded wheel against PyPI's published SHA-256."""
    verified = []
    names = [f for f in sorted(os.listdir(wheel_dir)) if f.endswith(".whl")]
    for i, fname in enumerate(names):
        parts = fname[:-4].split("-")
        dist, version = parts[0], parts[1]
        digest, _size = _pypi_file_digest(dist, version, fname,
                                          opener=opener)
        if not digest:
            raise DepsError("PyPI has no digest for %s; refusing to "
                            "install an unverifiable wheel." % fname)
        h = hashlib.sha256()
        with open(os.path.join(wheel_dir, fname), "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 256), b""):
                h.update(chunk)
        if h.hexdigest().lower() != digest.lower():
            raise DepsError("Checksum mismatch for %s -- discarded, "
                            "nothing was installed." % fname)
        verified.append(fname)
        if progress:
            progress(i + 1, len(names))
    if not verified:
        raise DepsError("No wheels were downloaded.")
    return verified


def _prune_site(site):
    """Drop spotdl's unused web stack etc. from a staging tree, leaving
    the tiny stubs its imports expect (same policy as the old vendor)."""
    for name in ("PIL", "pillow.libs", "pymongo", "bson", "gridfs",
                 "redis", "fastapi", "starlette", "uvicorn",
                 "datastar_py", "multipart", "jinja2", "h11", "anyio",
                 "opentelemetry", "bin"):
        shutil.rmtree(os.path.join(site, name), ignore_errors=True)
    for pkg, body in [
            ("redis", "class RedisError(Exception): pass\n"
                      "class Redis:\n def __init__(s,*a,**k): "
                      "raise RedisError('redis not installed')\n"),
            ("pymongo", "class MongoClient:\n"
                        " def __init__(s,*a,**k): "
                        "raise RuntimeError('pymongo not installed')\n")]:
        folder = os.path.join(site, pkg)
        if not os.path.isdir(folder):
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "__init__.py"), "w") as f:
                f.write(body)
    web = os.path.join(site, "spotdl", "web")
    if os.path.isdir(os.path.join(site, "spotdl")):
        shutil.rmtree(web, ignore_errors=True)
        os.makedirs(web, exist_ok=True)
        open(os.path.join(web, "__init__.py"), "w").close()
        for rel, body in [("spotdl/console/web.py",
                           "def web(*a,**k): raise RuntimeError("
                           "'spotdl web UI not installed')\n"),
                          ("spotdl/utils/web.py", "")]:
            p = os.path.join(site, rel)
            if os.path.isdir(os.path.dirname(p)):
                with open(p, "w") as f:
                    f.write(body)
    for dirpath, dirs, files in os.walk(site):
        if "__pycache__" in dirs:
            shutil.rmtree(os.path.join(dirpath, "__pycache__"),
                          ignore_errors=True)
            dirs.remove("__pycache__")
        for f in files:
            if f.endswith(".pyc"):
                _silent_remove(os.path.join(dirpath, f))
            elif f.endswith(".so") and not sys.platform.startswith("win"):
                # Native wheels ship unstripped (curl_cffi alone drops
                # ~24 MB); strip like the old vendor prune did.
                subprocess.run(["strip", "--strip-unneeded",
                                os.path.join(dirpath, f)],
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)


def install_python_lib(name, version, opener=None, background=False,
                       size_hint=None):
    """Install <name>==<version> (+ its closure) for the user.

    pip download -> verify every wheel's SHA-256 against PyPI ->
    install offline from those verified wheels into staging -> prune ->
    import health test in a subprocess -> atomic swap, previous tree
    kept for rollback. On any failure the working copy is untouched."""
    # Serialize with every other install/update: two threads staging
    # into the same folder corrupted each other (spotdl + rich at once).
    with _op_lock:
        return _install_python_lib_locked(name, version, opener,
                                          background, size_hint)


def _install_python_lib_locked(name, version, opener, background,
                               size_hint):
    py = _ensure_python(opener=opener, background=background)
    python = py["path"]
    root = os.path.join(deps_root(), name)
    staging = os.path.join(root, ".staging-%d-%d" % (os.getpid(),
                                                     threading.get_ident()))
    wheels = os.path.join(staging, "wheels")
    site = os.path.join(staging, "site-packages")
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(wheels, exist_ok=True)
    os.makedirs(site, exist_ok=True)
    _set_state("downloading", name, 0,
               "Downloading %s %s (~%d MB) from PyPI"
               % (name, version, round((size_hint or 0) / 1e6)),
               background=background, size=size_hint)
    try:
        pip = _pip_command(python, opener=opener, background=background)
        env = dict(os.environ, PIP_DISABLE_PIP_VERSION_CHECK="1",
                   PYTHONNOUSERSITE="1")
        # pip's vendored certifi ignores SSL_CERT_FILE; honour a
        # system/corporate CA bundle so installs work behind a proxy.
        if env.get("SSL_CERT_FILE") and \
                os.path.isfile(env["SSL_CERT_FILE"]):
            env.setdefault("PIP_CERT", env["SSL_CERT_FILE"])
        r = None
        for attempt in range(2):  # one retry: a dropped connection is common
            shutil.rmtree(wheels, ignore_errors=True)
            os.makedirs(wheels, exist_ok=True)
            r = subprocess.run(
                pip + ["download", "--only-binary=:all:", "--no-cache-dir",
                       "--retries", "5", "--timeout", "60",
                       "--index-url", "https://pypi.org/simple",
                       "--dest", wheels, "%s==%s" % (name, version)],
                capture_output=True, text=True, timeout=900, env=env)
            if r.returncode == 0:
                break
            if attempt == 0:
                _set_state("downloading", name, 5,
                           "Download interrupted — retrying %s once…"
                           % name, background=background)
        if r.returncode != 0:
            raise DepsError("pip download failed: %s"
                            % _pip_error(r.stderr or r.stdout))
        _set_state("installing", name, 60,
                   "Verifying %s wheels (SHA-256)…" % name,
                   background=background)
        verified = _verify_wheels(
            wheels, opener=opener,
            progress=lambda i, n: _set_state(
                "installing", name, 60 + int(25 * i / max(n, 1)),
                "Verifying %s wheels (SHA-256) %d/%d…" % (name, i, n),
                background=background))
        keep = [os.path.join(wheels, f) for f in verified
                if _norm_dist(f.split("-")[0]) not in _DROP_WHEELS]
        r = subprocess.run(
            pip + ["install", "--no-index", "--no-deps", "--no-compile",
                   "--no-cache-dir", "--target", site] + keep,
            capture_output=True, text=True, timeout=900, env=env)
        if r.returncode != 0:
            raise DepsError("pip install failed: %s"
                            % _pip_error(r.stderr or r.stdout))
        shutil.rmtree(wheels, ignore_errors=True)
        if name == "spotdl":
            _prune_site(site)
        _set_state("installing", name, 90,
                   "Testing %s %s…" % (name, version),
                   background=background)
        got = _probe_lib(python, site, name, force=True)
        if got != version:
            raise DepsError(
                "Downloaded %s failed its import test (%s); keeping the "
                "previous copy." % (name, got or "does not import"))
        # Atomic swap with rollback.
        current = os.path.join(root, "current")
        previous = os.path.join(root, "previous")
        final_site = os.path.join(staging, "final")
        os.replace(site, final_site)
        os.makedirs(final_site, exist_ok=True)
        holder = os.path.join(staging, "holder")
        os.makedirs(holder)
        os.replace(final_site, os.path.join(holder, "site-packages"))
        shutil.rmtree(previous, ignore_errors=True)
        had_current = os.path.isdir(current)
        if had_current:
            os.replace(current, previous)
        try:
            os.replace(holder, current)
            if _probe_lib(python, managed_lib_site(name), name, force=True) != version:
                raise DepsError("Installed %s failed its run check."
                                % name)
        except Exception:
            shutil.rmtree(current, ignore_errors=True)
            if had_current and os.path.isdir(previous):
                os.replace(previous, current)  # rollback
            raise
    except Exception as e:
        _set_state("error", name, 0, "", str(e), background=background)
        try:
            os.makedirs(deps_root(), exist_ok=True)
            with open(os.path.join(deps_root(), "install.log"), "a",
                      encoding="utf-8") as f:
                f.write("%s %s %s FAILED: %s\n" % (
                    time.strftime("%Y-%m-%d %H:%M:%S"), name, version, e))
        except Exception:
            pass
        raise DepsError(str(e)) if not isinstance(e, DepsError) else e
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    record = {"version": version, "path": managed_lib_site(name),
              "python": python, "installed_at": time.time()}
    _update_state(**{name: record})
    _set_state("done", name, 100, "%s %s installed." % (name, version),
               background=background)
    return record


def pypi_latest(dist, opener=None):
    with _open(PYPI_LATEST_API % dist, opener) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data["info"]["version"]


def install_spotdl(version=None, opener=None, background=False,
                   force=False):
    """Consent action for Spotify. Reuses a working existing spotdl
    that is already current -- never downloads a duplicate."""
    version = version or PINNED_SPOTDL
    existing = resolve_spotdl()
    if existing and existing.get("working") and not force and \
            _version_tuple(existing["version"]) >= _version_tuple(version):
        _update_state(spotdl_consent=True, spotdl_declined_at=None)
        return dict(existing, skipped="already-current")
    rec = install_python_lib("spotdl", version, opener=opener,
                             background=background,
                             size_hint=SPOTDL_DOWNLOAD_SIZE)
    _update_state(spotdl_consent=True, spotdl_declined_at=None)
    return rec


def install_rich(version=None, opener=None, background=False,
                 force=False):
    version = version or PINNED_RICH
    existing = resolve_rich()
    if existing and not force and \
            _version_tuple(existing["version"]) >= _version_tuple(version):
        return dict(existing, skipped="already-current")
    rec = install_python_lib("rich", version, opener=opener,
                             background=background,
                             size_hint=RICH_DOWNLOAD_SIZE)
    _update_state(rich_consent=True, rich_declined_at=None)
    return rec


def set_custom_spotdl(path):
    path = os.path.abspath(os.path.expanduser((path or "").strip()))
    _update_state(custom_spotdl=path)
    resolved = resolve_spotdl()
    if not resolved or not resolved.get("working"):
        _update_state(custom_spotdl=None)
        raise DepsError("That path does not run as spotdl: %s" % path)
    return resolved


def set_custom_python(path):
    path = os.path.abspath(os.path.expanduser((path or "").strip()))
    version = _probe_python(path)
    if not version or version[:2] < MIN_PYTHON:
        raise DepsError("That file is not Python 3.11+: %s" % path)
    _update_state(custom_python=path)
    return {"path": path, "version": ".".join(map(str, version)),
            "source": "custom"}
