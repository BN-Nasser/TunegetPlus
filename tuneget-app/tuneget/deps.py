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
* ffmpeg + ffprobe -- NOT bundled anywhere. Resolution order:
  ``TUNEGET_FFMPEG`` env, a path the user picked in Settings, the managed
  copy in the user data folder, ``PATH``, then well-known install locations.
  A candidate only counts if ``-version`` actually runs (a binary that
  exists but cannot load its libraries is exactly how the Snap 1.4.0
  "merging of multiple formats but ffmpeg is not installed" bug happened).
  Note on Snap: strict confinement cannot reliably execute the *host's*
  ffmpeg, so under Snap the managed copy lives in the Snap user data folder
  (``$SNAP_USER_DATA/deps``) -- installed after the user's consent, still
  not part of the snap package itself.
* yt-dlp -- a small pure-Python baseline ships with Tuneget so the very
  first run works offline/before consent; the manager can additionally
  install the newest yt-dlp wheel from PyPI into the user folder and put it
  first on ``sys.path`` on the next start, so YouTube fixes arrive without
  waiting for a Tuneget release. A broken external copy falls back to the
  bundled baseline.
* spotdl -- deliberately NOT externalised in this round: it is a library
  API (not an executable) with a large native dependency tree (curl_cffi,
  rapidfuzz, pydantic-core, ...). Moving it to a user-managed venv would
  risk breaking Spotify for a saving the pruned package already mostly
  achieves. It stays bundled; see docs/DEPENDENCIES.md.

Safety: HTTPS only, pinned first-install builds with SHA-256, update
archives verified against the digest published by GitHub/PyPI, extraction
restricted to the expected members (no path traversal, no symlinks),
staging + atomic rename with the previous copy kept for rollback, no sudo /
admin, no silent first download.
"""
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

# Live install progress, polled by the UI / CLI.
STATE = {"state": "idle", "what": "", "pct": 0, "message": "", "error": ""}
_lock = threading.Lock()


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

    Existence is not enough -- the binary must actually run."""
    if not path or not os.path.isfile(path):
        return None
    try:
        r = subprocess.run([path, "-hide_banner", "-version"],
                           capture_output=True, text=True, timeout=15)
    except Exception:
        return None
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        return None
    m = re.search(re.escape(name) + r" version (\S+)", out)
    return m.group(1) if m else None


def _exe(name):
    return name + (".exe" if sys.platform.startswith("win") else "")


def managed_ffmpeg_dir():
    return os.path.join(deps_root(), "ffmpeg", "current", "bin")


def _known_locations():
    out = []
    if sys.platform.startswith("win"):
        for base in (os.environ.get("LOCALAPPDATA", ""),
                     os.environ.get("ProgramData", ""),
                     os.path.expanduser("~")):
            if not base:
                continue
            out += [os.path.join(base, "Microsoft", "WinGet", "Links",
                                 "ffmpeg.exe"),
                    os.path.join(base, "chocolatey", "bin", "ffmpeg.exe"),
                    os.path.join(base, "scoop", "shims", "ffmpeg.exe")]
    elif sys.platform == "darwin":
        out += ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg",
                "/opt/local/bin/ffmpeg"]
    else:
        out += ["/usr/bin/ffmpeg", "/usr/local/bin/ffmpeg",
                "/snap/bin/ffmpeg",
                os.path.join(os.path.expanduser("~"), ".local", "bin",
                             "ffmpeg")]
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


def resolve_ffmpeg():
    """-> {path, ffprobe, version, source} for the first runnable ffmpeg,
    or None. ``source`` is env|custom|managed|system."""
    for path, source in ffmpeg_candidates():
        version = probe_binary(path, "ffmpeg")
        if version:
            folder = os.path.dirname(os.path.abspath(path))
            probe = os.path.join(folder, _exe("ffprobe"))
            if not probe_binary(probe, "ffprobe"):
                alt = shutil.which("ffprobe")
                probe = alt if alt and probe_binary(alt, "ffprobe") else None
            return {"path": path, "ffprobe": probe, "version": version,
                    "source": source, "dir": folder}
    return None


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
def _set_state(state, what="", pct=0, message="", error=""):
    STATE.update(state=state, what=what, pct=pct, message=message,
                 error=error)


def install_ffmpeg(offer=None, opener=None):
    """Download, verify, stage, probe, then atomically swap into
    <deps>/ffmpeg/current. The previous copy becomes ffmpeg/previous and
    is restored if the new one does not run. Returns the resolve dict."""
    offer = offer or ffmpeg_install_offer()
    if not offer:
        raise DepsError(
            "No managed ffmpeg build for %s. Install ffmpeg with your "
            "system package manager (macOS: brew install ffmpeg) and "
            "Tuneget will find it." % platform_key())
    root = os.path.join(deps_root(), "ffmpeg")
    downloads = os.path.join(deps_root(), "downloads")
    os.makedirs(root, exist_ok=True)
    archive = os.path.join(downloads, offer["file"])
    staging = os.path.join(root, ".staging-%d" % os.getpid())
    shutil.rmtree(staging, ignore_errors=True)
    _set_state("downloading", "ffmpeg", 0,
               "Downloading ffmpeg (~%d MB) from %s"
               % (round(offer["size"] / 1e6), offer["source"]))
    try:
        download_verified(
            offer["url"], archive, offer["sha256"], offer["size"],
            opener=opener,
            progress=lambda p: _set_state("downloading", "ffmpeg", p,
                                          STATE["message"]))
        _set_state("installing", "ffmpeg", 99, "Verifying and installing…")
        extract_ffmpeg_archive(archive, os.path.join(staging, "bin"))
        version = probe_binary(os.path.join(staging, "bin", _exe("ffmpeg")),
                               "ffmpeg")
        probe_v = probe_binary(os.path.join(staging, "bin", _exe("ffprobe")),
                               "ffprobe")
        if not version or not probe_v:
            raise DepsError("Downloaded ffmpeg does not run on this "
                            "computer; keeping the previous copy.")
        current = os.path.join(root, "current")
        previous = os.path.join(root, "previous")
        shutil.rmtree(previous, ignore_errors=True)
        had_current = os.path.isdir(current)
        if had_current:
            os.replace(current, previous)
        try:
            os.replace(staging, current)
            if not probe_binary(os.path.join(current, "bin",
                                             _exe("ffmpeg")), "ffmpeg"):
                raise DepsError("Installed ffmpeg failed its run check.")
        except Exception:
            shutil.rmtree(current, ignore_errors=True)
            if had_current and os.path.isdir(previous):
                os.replace(previous, current)  # rollback
            raise
    except Exception as e:
        shutil.rmtree(staging, ignore_errors=True)
        _set_state("error", "ffmpeg", 0, "", str(e))
        raise DepsError(str(e)) if not isinstance(e, DepsError) else e
    finally:
        _silent_remove(archive)
    _update_state(consent=True, declined_at=None,
                  ffmpeg={"version": version, "tag": offer.get("tag"),
                          "file": offer["file"],
                          "installed_at": time.time()})
    _set_state("done", "ffmpeg", 100, "ffmpeg %s installed." % version)
    return resolve_ffmpeg()


def _version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or "")))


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


def activate_external_yt_dlp():
    """Put the user-managed yt-dlp first on sys.path (call before importing
    yt_dlp). Returns its folder or None."""
    ext = external_yt_dlp()
    if ext and ext["path"] not in sys.path:
        sys.path.insert(0, ext["path"])
        return ext["path"]
    return None


def install_yt_dlp(info=None, opener=None):
    """Install the newest yt-dlp wheel into <deps>/python/yt-dlp-<version>.
    Verified against PyPI's SHA-256, import-tested in a subprocess, then
    recorded as current; the previous version folder is kept. Takes effect
    on the next Tuneget start (the running process keeps its loaded copy)."""
    info = info or yt_dlp_latest(opener=opener)
    root = os.path.join(deps_root(), "python")
    dest = os.path.join(root, "yt-dlp-" + info["version"])
    if external_yt_dlp() and load_state()["yt_dlp"].get(
            "version") == info["version"]:
        return load_state()["yt_dlp"]
    downloads = os.path.join(deps_root(), "downloads")
    wheel = os.path.join(downloads, info["file"])
    staging = dest + ".staging-%d" % os.getpid()
    shutil.rmtree(staging, ignore_errors=True)
    _set_state("downloading", "yt-dlp", 0,
               "Downloading yt-dlp %s (~%.1f MB) from %s"
               % (info["version"], info["size"] / 1e6, YT_DLP_SOURCE_NAME))
    try:
        download_verified(info["url"], wheel, info["sha256"], info["size"],
                          opener=opener,
                          progress=lambda p: _set_state(
                              "downloading", "yt-dlp", p, STATE["message"]))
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
        _set_state("error", "yt-dlp", 0, "", str(e))
        raise DepsError(str(e)) if not isinstance(e, DepsError) else e
    finally:
        _silent_remove(wheel)
    record = {"version": info["version"], "path": dest,
              "installed_at": time.time()}
    _update_state(consent=True, declined_at=None, yt_dlp=record)
    _set_state("done", "yt-dlp", 100,
               "yt-dlp %s installed (active on next start)."
               % info["version"])
    return record


def install_all(opener=None):
    """Consent action: install ffmpeg if missing/unmanaged-needed and the
    newest yt-dlp. System ffmpeg is left alone (no duplicate download)."""
    result = {}
    resolved = resolve_ffmpeg()
    if not resolved:
        result["ffmpeg"] = install_ffmpeg(opener=opener)
    else:
        result["ffmpeg"] = resolved
    result["yt_dlp"] = install_yt_dlp(opener=opener)
    _update_state(consent=True, declined_at=None)
    return result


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


def check_updates(opener=None):
    """Ask the sources what is newest. Downloads nothing."""
    st = load_state()
    out = {"checked_at": time.time(), "ffmpeg": None, "yt_dlp": None}
    try:
        latest = ffmpeg_latest(opener=opener)
        installed_tag = (st.get("ffmpeg") or {}).get("tag")
        if latest:
            out["ffmpeg"] = {"latest_tag": latest["tag"],
                             "installed_tag": installed_tag,
                             "update_available": bool(
                                 installed_tag
                                 and latest["tag"] != installed_tag),
                             "offer": latest}
    except Exception as e:
        out["ffmpeg"] = {"error": str(e)}
    try:
        latest = yt_dlp_latest(opener=opener)
        installed = (st.get("yt_dlp") or {}).get("version")
        out["yt_dlp"] = {"latest": latest["version"],
                         "installed": installed,
                         "update_available": bool(
                             installed and _version_tuple(latest["version"])
                             > _version_tuple(installed)),
                         "offer": latest}
    except Exception as e:
        out["yt_dlp"] = {"error": str(e)}
    _update_state(last_check=out["checked_at"])
    return out


def update_all(opener=None, busy=None, auto=False):
    """Apply available updates to the *managed* copies. A system ffmpeg is
    never touched (its package manager owns it). Skips while busy."""
    if busy and busy():
        return {"skipped": "busy"}
    checks = check_updates(opener=opener)
    done = {}
    ff = checks.get("ffmpeg") or {}
    if ff.get("update_available") and ff.get("offer"):
        installed_at = (load_state().get("ffmpeg") or {}).get(
            "installed_at") or 0
        if auto and time.time() - installed_at < FFMPEG_AUTO_UPDATE_INTERVAL:
            done["ffmpeg"] = {"skipped": "monthly auto-update cadence"}
        else:
            done["ffmpeg"] = install_ffmpeg(ff["offer"], opener=opener)
    yd = checks.get("yt_dlp") or {}
    if yd.get("update_available") and yd.get("offer"):
        done["yt_dlp"] = install_yt_dlp(yd["offer"], opener=opener)
    return {"checked": checks, "updated": done}


def maybe_auto_update_async(busy=None):
    """Background auto-update: only after first consent, only if enabled,
    at most once per CHECK_INTERVAL, never while a download runs."""
    st = load_state()
    if not st.get("consent") or st.get("auto_update") is False:
        return None
    if time.time() - (st.get("last_check") or 0) < CHECK_INTERVAL:
        return None

    def work():
        try:
            update_all(busy=busy, auto=True)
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
        try:
            import importlib.metadata as md
            bundled_yt_dlp = md.version("yt-dlp")
        except Exception:
            bundled_yt_dlp = None
    st = load_state()
    resolved = resolve_ffmpeg()
    offer = None if resolved else ffmpeg_install_offer()
    ext = external_yt_dlp()
    return {
        "root": deps_root(),
        "platform": platform_key(),
        "consent": bool(st.get("consent")),
        "declined": bool(st.get("declined_at")),
        "auto_update": st.get("auto_update") is not False,
        "last_check": st.get("last_check"),
        "install_state": dict(STATE),
        # First-run prompt: ffmpeg missing, user has not declined, and a
        # managed build exists for this platform.
        "needs_consent": bool(not resolved and offer
                              and not st.get("declined_at")),
        "ffmpeg": {
            "found": bool(resolved),
            "path": resolved["path"] if resolved else None,
            "ffprobe": resolved["ffprobe"] if resolved else None,
            "version": resolved["version"] if resolved else None,
            "source": resolved["source"] if resolved else None,
            "managed": bool(resolved and resolved["source"] == "managed"),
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
            "source": YT_DLP_SOURCE_NAME,
        },
        "spotdl": {
            "version": spotdl_version,
            "bundled": True,
            "note": "Bundled library (native dependency tree); updates "
                    "with Tuneget releases.",
        },
    }
