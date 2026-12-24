"""External dependency manager: heavy / fast-moving tools live with the user,
not inside the Tuneget package.

Why this exists
---------------
Mohamed's rule: the program stays small. ffmpeg/ffprobe (a ~65 MB download on
Linux, ~206 MB on Windows) must NOT be bundled into the Snap / .deb / .exe.
On first need Tuneget asks the user, then installs a verified copy into the
user's own data folder and connects to it. After that first consent the copy
is kept up to date automatically (checked at most once a day, in the
background, never while a download is running, old copy kept until the new
one proves it runs).

What is managed here
--------------------
* ffmpeg + ffprobe -- NOT bundled anywhere. An existing usable copy is
  always reused and never downloaded again: ``TUNEGET_FFMPEG`` env and a
  path the user picked in Settings win outright; otherwise the managed
  copy, ``PATH`` and well-known install locations are all probed and the
  newest runnable version wins (ties prefer the system copy). A download
  happens only when nothing runnable exists, ffprobe is missing
  everywhere, or the existing copy is genuinely old (pre-6.0 release, or
  an FFmpeg-Builds autobuild older than the latest) -- and then only
  after consent / with auto-update enabled. A working copy whose version
  cannot be parsed is used as-is, never force-replaced.
  A candidate only counts if ``-version`` actually runs (a binary that
  exists but cannot load its libraries is exactly how the Snap 1.4.0
  "merging of multiple formats but ffmpeg is not installed" bug happened).
  Note on Snap: strict confinement cannot reliably execute the *host's*
  ffmpeg, so under Snap the managed copy lives in the Snap user data folder
  (``$SNAP_USER_DATA/deps``) -- installed after the user's consent, still
  not part of the snap package itself.
* yt-dlp -- a small pure-Python baseline ships with Tuneget so the very
  first run works offline/before consent. An existing system yt-dlp
  (pip/pipx/apt/Homebrew package, or the ``yt-dlp`` command) that is
  current is reused and never downloaded again; only when every existing
  copy is older than the newest PyPI wheel does the manager install that
  wheel into the user folder (after consent / auto-update), effective on
  the next start. A broken external copy falls back to the baseline.
* spotdl -- deliberately NOT externalised in this round: it is a library
  API (not an executable) with a large native dependency tree (curl_cffi,
  rapidfuzz, pydantic-core, ...). Moving it to a user-managed venv would
  risk breaking Spotify for a saving the pruned package already mostly
  achieves. It stays bundled; see docs/DEPENDENCIES.md.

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
        "size": 65044916, "installed_size": 345000000,
        "sha256": "655fedb21033f96b41ba31fbb8f94292cfeedc5ba0a0eda06029b6f60b58f9fe",
    },
    "linux-arm64": {
        "file": "ffmpeg-N-130654-g60d0ee1d1e-linuxarm64-gpl.tar.xz",
        "size": 54852496, "installed_size": 300000000,
        "sha256": "e1686797031e1303d123a9c7577b8120ca9c87772ee72977fadd54763029f19a",
    },
    "win-x64": {
        "file": "ffmpeg-N-130654-g60d0ee1d1e-win64-gpl.zip",
        "size": 206393819, "installed_size": 350000000,
        "sha256": "fb42ab1220387c6368cc549ace29d9750ba40540e151a731e1a90d0e45b14a8b",
    },
    "win-arm64": {
        "file": "ffmpeg-N-130654-g60d0ee1d1e-winarm64-gpl.zip",
        "size": 146598633, "installed_size": 300000000,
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
CHECK_INTERVAL = 24 * 3600  # auto-update check at most once a day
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
_op_lock = threading.Lock()  # one install/update operation at a time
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


def extract_ffmpeg_archive(archive, dest_bin):
    """Extract ONLY bin/ffmpeg(.exe) and bin/ffprobe(.exe) from a
    yt-dlp/FFmpeg-Builds tar.xz/zip. Everything else (ffplay, docs, ...)
    is ignored; traversal/symlink members are refused."""
    wanted = {_exe("ffmpeg"), _exe("ffprobe")}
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
        extract_ffmpeg_archive(archive, os.path.join(staging, "bin"))
        version = probe_binary(os.path.join(staging, "bin", _exe("ffmpeg")),
                               "ffmpeg")
        probe_v = probe_binary(os.path.join(staging, "bin", _exe("ffprobe")),
                               "ffprobe")
        if not version or not probe_v:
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
    try:
        import importlib.metadata as md
        return md.version("yt-dlp")
    except Exception:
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
    if not cands:
        return {"version": None, "source": None, "path": None,
                "importable": False}
    return max(cands, key=lambda c: _version_tuple(c["version"]))


ACTIVE_YT_DLP_SOURCE = "bundled"


def activate_external_yt_dlp():
    """Put the newest existing importable yt-dlp (user-managed or the
    user's own system package) first on sys.path -- call before
    importing yt_dlp. Only when it is actually newer than the bundled
    baseline; an equal/older copy is left alone. Returns its folder
    or None."""
    global ACTIVE_YT_DLP_SOURCE
    bundled = _bundled_yt_dlp_version()
    eff = effective_yt_dlp(bundled)
    if (eff["importable"] and eff["path"]
            and eff["source"] in ("managed", "system")
            and _version_tuple(eff["version"])
            > _version_tuple(bundled)):
        if eff["path"] not in sys.path:
            sys.path.insert(0, eff["path"])
        ACTIVE_YT_DLP_SOURCE = eff["source"]
        return eff["path"]
    ACTIVE_YT_DLP_SOURCE = "bundled"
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


def install_all(opener=None, busy=None, background=False):
    """Consent action. Downloads ONLY what is missing or genuinely old:
    an existing current ffmpeg / yt-dlp is reused as-is (zero download),
    a missing ffprobe or a pre-6.0 / stale-autobuild ffmpeg gets the
    managed pair, and yt-dlp is fetched only when every existing copy
    is older than the newest wheel."""
    if not _op_lock.acquire(blocking=False):
        return {"skipped": "already-running"}
    try:
        result = {}
        apply_pending_ffmpeg(busy=busy)
        resolved = resolve_ffmpeg()
        pend = pending_ffmpeg()
        if pend:
            result["ffmpeg"] = dict(resolved or {}, pending=pend)
        elif not resolved or not resolved["ffprobe"]:
            # Missing entirely, or ffmpeg exists but no ffprobe anywhere:
            # the managed archive is the verified source for the pair.
            # An existing newer ffmpeg still wins resolution afterwards;
            # the managed ffprobe pairs with it.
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
            if not resolved:
                raise
            result["yt_dlp"] = effective_yt_dlp()  # keep working copy
        _update_state(consent=True, declined_at=None)
        if STATE["state"] not in ("ready", "error"):
            _set_state("done", "", 100,
                       "Dependencies ready — existing copies reused, "
                       "nothing extra downloaded.",
                       background=background)
        return result
    finally:
        _op_lock.release()


def decline():
    """User said 'later': remember it, never nag again; fallback stays on.
    Installing later from Settings / `tg deps install` still works."""
    _update_state(declined_at=time.time())


def set_auto_update(enabled):
    _update_state(auto_update=bool(enabled))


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
            elif not resolved["ffprobe"]:
                available, reason = True, "ffprobe missing"
            else:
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
    summary = {k: {"update_available": bool((out.get(k) or {}).get(
        "update_available")), "reason": (out.get(k) or {}).get("reason"),
        "error": (out.get(k) or {}).get("error")}
        for k in ("ffmpeg", "yt_dlp")}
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
    if time.time() - (st.get("last_check") or 0) < CHECK_INTERVAL:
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
    if spotdl_version is None:
        try:
            import importlib.metadata as md
            spotdl_version = md.version("spotdl")
        except Exception:
            spotdl_version = None
    if bundled_yt_dlp is None:
        bundled_yt_dlp = _bundled_yt_dlp_version()
    st = load_state()
    resolved = resolve_ffmpeg()
    pend = pending_ffmpeg()
    # Offer a download only when something is actually missing: no
    # runnable ffmpeg, or ffmpeg without any ffprobe. A current
    # existing copy gets no offer and no prompt.
    offer = (ffmpeg_install_offer()
             if (not resolved or not resolved["ffprobe"]) and not pend
             else None)
    ext = external_yt_dlp()
    eff = effective_yt_dlp(bundled_yt_dlp)
    return {
        "root": deps_root(),
        "platform": platform_key(),
        "consent": bool(st.get("consent")),
        "declined": bool(st.get("declined_at")),
        "auto_update": st.get("auto_update") is not False,
        "last_check": st.get("last_check"),
        "last_check_result": st.get("last_check_result"),
        "install_state": dict(STATE),
        # First-run prompt only when ffmpeg/ffprobe is missing, the
        # user has not declined, and a managed build exists. An
        # existing working copy never prompts.
        "needs_consent": bool(offer and not st.get("declined_at")),
        "ffmpeg": {
            "found": bool(resolved),
            "path": resolved["path"] if resolved else None,
            "ffprobe": resolved["ffprobe"] if resolved else None,
            "ffprobe_missing": bool(resolved and not resolved["ffprobe"]),
            "version": resolved["version"] if resolved else None,
            "source": resolved["source"] if resolved else None,
            "managed": bool(resolved and resolved["source"] == "managed"),
            "pending_version": pend.get("version") if pend else None,
            "install_offer": offer,
            "system_hint": ("brew install ffmpeg"
                            if platform_key().startswith("darwin")
                            else "sudo apt install ffmpeg · "
                                 "winget install ffmpeg"),
            "snap_note": bool(os.environ.get("SNAP_USER_DATA")),
        },
        "yt_dlp": {
            "bundled_version": bundled_yt_dlp,
            "external_version": ext["version"] if ext else None,
            "external_path": ext["path"] if ext else None,
            "effective_version": eff["version"],
            "effective_source": eff["source"],
            "effective_path": eff["path"],
            "source": YT_DLP_SOURCE_NAME,
        },
        "spotdl": {
            "version": spotdl_version,
            "bundled": True,
            "note": "Bundled library (native dependency tree); updates "
                    "with Tuneget releases.",
        },
    }
