"""In-app update for Tuneget itself (distinct from dependency updates).

Source of truth: the latest GitHub Release of BN-Nasser/TunegetPlus
(``/releases/latest``). A release only becomes an in-app update when it
carries an asset for this platform:

- Windows: ``tuneget.exe`` (+ ``tg.exe`` companion, downloaded together)
- Linux (outside Snap): ``*.deb`` preferred, then ``*.AppImage``, then
  the plain ``tuneget`` binary
- Linux (Snap): no download -- Snap refreshes itself; the UI shows the
  honest ``snap refresh`` guidance instead of faking an install
- macOS: ``*.dmg`` / ``*.zip``
- Android (mobile app): ``*.apk`` (handled by the mobile shell)

``TUNEGET_UPDATE_URL`` overrides the endpoint (tests / mirrors); it may
serve either the GitHub release JSON shape or the legacy ``latest.json``
shape ``{version, notes, windows_url, linux_url, released}``.

Settings + cache live in the shared deps state file under ``app_*`` keys,
so the background checker, the CLI and the UI all agree. Network failure
is silent: the cached result (if any) is returned and nothing nags.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request

from . import __version__

RELEASES_API = ("https://api.github.com/repos/BN-Nasser/TunegetPlus"
                "/releases/latest")
RELEASES_PAGE = "https://github.com/BN-Nasser/TunegetPlus/releases"
INTERVAL_CHOICES_HOURS = (1, 6, 12, 24, 72, 168, 0)
STATE = {"state": "idle", "pct": 0, "file": "", "files": [],
         "error": "", "version": "", "bytes_done": 0, "bytes_total": 0}
_cancel = threading.Event()
_lock = threading.Lock()


def parse_version(v):
    """Semver-ish tuple; a release outranks its prereleases."""
    s = str(v or "").strip().lstrip("vV").split("+", 1)[0]
    core, _, pre = s.partition("-")
    nums = []
    for p in core.split("."):
        d = "".join(ch for ch in p if ch.isdigit())
        nums.append(int(d) if d else 0)
    while len(nums) < 3:
        nums.append(0)
    if not pre:
        return tuple(nums[:3]) + (1, ())
    parts = tuple((0, int(p)) if p.isdigit() else (1, p)
                  for p in pre.split(".") if p)
    return tuple(nums[:3]) + (0, parts)


def is_newer(latest, current=None):
    return parse_version(latest) > parse_version(current or __version__)


def _vt(v):
    return parse_version(v)[:3]


def _state():
    from . import deps
    return deps.load_state()


def _save(**kw):
    from . import deps
    return deps._update_state(**kw)


def settings(state=None):
    st = _state() if state is None else state
    try:
        hours = int(st.get("app_check_interval_hours", 24))
    except (TypeError, ValueError):
        hours = 24
    if hours not in INTERVAL_CHOICES_HOURS:
        hours = 24
    return {
        "auto_check": st.get("app_auto_check") is not False,
        "check_interval_hours": hours,
        "notify": st.get("app_notify") is not False,
        "skipped_version": st.get("app_skipped_version") or "",
        "remind_after": st.get("app_remind_after") or 0,
        "last_check": st.get("app_last_check") or 0,
        "notified_version": st.get("app_notified_version") or "",
    }


def set_settings(auto_check=None, check_interval_hours=None, notify=None):
    kw = {}
    if auto_check is not None:
        kw["app_auto_check"] = bool(auto_check)
    if check_interval_hours is not None:
        hours = int(check_interval_hours)
        if hours not in INTERVAL_CHOICES_HOURS:
            raise ValueError("Check interval must be one of: %s hours"
                             % ", ".join(str(h)
                                         for h in INTERVAL_CHOICES_HOURS))
        kw["app_check_interval_hours"] = hours
    if notify is not None:
        kw["app_notify"] = bool(notify)
    if kw:
        _save(**kw)
    return settings()


def remind_later(hours=24):
    _save(app_remind_after=time.time() + max(1, hours) * 3600)
    return settings()


def skip_version(version):
    _save(app_skipped_version=str(version or ""))
    return settings()


def clear_skip():
    _save(app_skipped_version="", app_remind_after=0)
    return settings()


def should_prompt(result, state=None, now=None):
    if not result or not result.get("available"):
        return False
    s = settings(state)
    if s["skipped_version"] and \
            parse_version(s["skipped_version"]) >= \
            parse_version(result.get("latest")):
        return False
    if (now or time.time()) < (s["remind_after"] or 0):
        return False
    return True


def is_snap():
    return bool(os.environ.get("SNAP") or os.environ.get("SNAP_USER_DATA"))


def platform_key():
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "snap" if is_snap() else "linux"


def _asset(name, url, size=0, digest=""):
    return {"name": name, "url": url, "size": int(size or 0),
            "digest": digest or ""}


def select_assets(assets, platform=None):
    platform = platform or platform_key()
    norm = []
    for a in assets or []:
        name = a.get("name") or ""
        url = a.get("browser_download_url") or a.get("url") or ""
        if name and url:
            norm.append(_asset(name, url, a.get("size"),
                               a.get("digest") or ""))
    by_name = {a["name"].lower(): a for a in norm}

    def first(pred):
        for a in norm:
            if pred(a["name"].lower()):
                return a
        return None

    if platform == "windows":
        main = by_name.get("tuneget.exe") or first(
            lambda n: n.endswith(".exe") and "tuneget" in n
            and not n.startswith("tg"))
        if not main:
            return []
        out = [main]
        if by_name.get("tg.exe"):
            out.append(by_name["tg.exe"])
        return out
    if platform == "snap":
        return []
    if platform == "macos":
        a = first(lambda n: n.endswith(".dmg")) or \
            first(lambda n: n.endswith(".zip") and "mac" in n)
        return [a] if a else []
    if platform == "android":
        a = first(lambda n: n.endswith(".apk"))
        return [a] if a else []
    a = first(lambda n: n.endswith(".deb")) or \
        first(lambda n: n.endswith(".appimage")) or \
        by_name.get("tuneget") or \
        first(lambda n: n in ("tuneget-linux", "tuneget_linux"))
    return [a] if a else []


def install_guidance(platform=None):
    platform = platform or platform_key()
    return {
        "snap": {"kind": "snap", "title": "Snap updates itself",
                 "body": ("Tuneget was installed from the Snap Store, so "
                          "the new version arrives through Snap "
                          "automatically. To get it right now, run:"),
                 "command": "sudo snap refresh tuneget",
                 "action_label": "Copy refresh command"},
        "windows": {"kind": "windows",
                    "title": "Replace the two .exe files",
                    "body": ("Windows cannot replace a running program. "
                             "Close Tuneget, then move the downloaded "
                             "tuneget.exe and tg.exe over the old ones "
                             "(same folder), and start Tuneget again. "
                             "Or just run the new tuneget.exe from the "
                             "updates folder."),
                    "command": "", "action_label": "Open updates folder"},
        "linux": {"kind": "linux", "title": "Install the downloaded package",
                  "body": ("Open the downloaded file to install it (.deb "
                           "opens your software center and may ask for "
                           "your password; an AppImage/binary just "
                           "runs). Then restart Tuneget."),
                  "command": "",
                  "action_label": "Install / run downloaded file"},
        "macos": {"kind": "macos", "title": "Open the downloaded file",
                  "body": "Open the download and replace Tuneget in "
                          "Applications.",
                  "command": "", "action_label": "Open updates folder"},
        "android": {"kind": "android", "title": "Android installs the update",
                    "body": ("Android shows its own install screen. If "
                             "it asks, allow Tuneget to install apps "
                             "once."),
                    "command": "", "action_label": "Install update"},
    }.get(platform, {})


def _url():
    return os.environ.get("TUNEGET_UPDATE_URL") or RELEASES_API


def _fetch_json(url, opener=None, timeout=10):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Tuneget/" + __version__,
        "Accept": "application/vnd.github+json",
        "Cache-Control": "no-cache"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=timeout) as f:
        return json.loads(f.read().decode("utf-8"))


def parse_release(data, platform=None, current=None):
    current = current or __version__
    platform = platform or platform_key()
    r = {"current": current, "latest": current, "notes": "", "url": "",
         "available": False, "ok": False, "platform": platform,
         "assets": [], "size": 0, "released": "", "release_url": "",
         "guidance": install_guidance(platform)}
    if not isinstance(data, dict):
        return r
    if data.get("tag_name") or ("assets" in data and "version" not in data):
        latest = str(data.get("tag_name") or data.get("name") or
                     current).strip().lstrip("vV")
        m = re.search(r"\d+\.\d+(?:\.\d+)?(?:-[0-9A-Za-z.-]+)?", latest)
        latest = m.group(0) if m else current
        r.update(latest=latest, notes=(data.get("body") or "").strip(),
                 released=(data.get("published_at") or "")[:10],
                 release_url=data.get("html_url") or RELEASES_PAGE,
                 ok=True)
        picked = select_assets(data.get("assets") or [], platform)
    else:
        latest = str(data.get("version", current)).strip().lstrip("vV")
        r.update(latest=latest, notes=data.get("notes", "") or "",
                 released=data.get("released", "") or "",
                 release_url=data.get("release_url") or RELEASES_PAGE,
                 ok=True)
        key = {"windows": "windows_url", "macos": "macos_url",
               "android": "android_url"}.get(platform, "linux_url")
        url = data.get(key) or ""
        picked = [_asset(os.path.basename(url.split("?")[0]) or
                         "tuneget-update", url,
                         data.get("size") or 0)] if url else []
        if platform == "windows" and data.get("tg_url"):
            picked.append(_asset("tg.exe", data["tg_url"]))
        if platform == "snap":
            picked = []
    r["assets"] = picked
    r["size"] = sum(a["size"] for a in picked)
    r["url"] = picked[0]["url"] if picked else ""
    newer = is_newer(r["latest"], current)
    r["available"] = bool(newer and (picked or platform == "snap"))
    r["newer_without_asset"] = bool(newer and not picked
                                    and platform != "snap")
    return r


def cached_result(state=None):
    st = _state() if state is None else state
    c = st.get("app_update_cache")
    if isinstance(c, dict) and c.get("latest"):
        c = dict(c)
        c["current"] = __version__
        c["available"] = bool(
            is_newer(c["latest"]) and
            (c.get("assets") or c.get("platform") == "snap"))
        c["cached"] = True
        c.setdefault("guidance", install_guidance(c.get("platform")))
        return c
    return None


def _empty(platform=None, **kw):
    r = {"current": __version__, "latest": __version__,
         "available": False, "ok": False, "assets": [], "notes": "",
         "url": "", "size": 0, "platform": platform or platform_key(),
         "guidance": install_guidance(platform)}
    r.update(kw)
    return r


def check(force=False, opener=None, platform=None):
    """Check for a newer Tuneget. Silent offline (returns cache)."""
    s = settings()
    if not force:
        if not s["auto_check"]:
            return cached_result() or _empty(platform,
                                             skipped="checks-off")
        interval = s["check_interval_hours"] * 3600
        if interval and time.time() - (s["last_check"] or 0) < interval:
            c = cached_result()
            if c:
                return c
    try:
        data = _fetch_json(_url(), opener=opener)
        r = parse_release(data, platform=platform)
    except Exception as e:
        c = cached_result()
        if c:
            c["error"] = str(e)[:160]
            return c
        return _empty(platform, error=str(e)[:160])
    r["checked_at"] = time.time()
    try:
        _save(app_last_check=r["checked_at"], app_update_cache={
            k: r.get(k) for k in
            ("latest", "notes", "url", "assets", "size", "released",
             "release_url", "platform", "available", "ok",
             "newer_without_asset")})
    except Exception:
        pass
    return r


def status():
    s = settings()
    c = cached_result()
    return {"current": __version__, "settings": s, "result": c,
            "download": dict(STATE), "platform": platform_key(),
            "guidance": install_guidance(),
            "should_prompt": should_prompt(c) if c else False}


def deep_link_fragment():
    return "#tab=settings&settings=updates&appupdate=1"


def cancel_download():
    _cancel.set()
    if STATE["state"] == "downloading":
        STATE["state"] = "cancelling"
    return dict(STATE)


def _download_one(asset, dest_dir, opener=None):
    name = os.path.basename(asset["name"]) or "tuneget-update"
    path = os.path.join(dest_dir, name)
    req = urllib.request.Request(asset["url"], headers={
        "User-Agent": "Tuneget/" + __version__})
    open_fn = opener or urllib.request.urlopen
    sha = hashlib.sha256()
    try:
        with open_fn(req, timeout=60) as f, \
                open(path + ".part", "wb") as o:
            total = int(f.headers.get("Content-Length") or
                        asset["size"] or 0)
            while True:
                if _cancel.is_set():
                    raise InterruptedError("cancelled")
                b = f.read(1 << 16)
                if not b:
                    break
                o.write(b)
                sha.update(b)
                STATE["bytes_done"] += len(b)
                if STATE["bytes_total"]:
                    STATE["pct"] = round(
                        STATE["bytes_done"] * 100 /
                        STATE["bytes_total"], 1)
                elif total:
                    STATE["pct"] = round(
                        min(STATE["bytes_done"], total) * 100 / total, 1)
    except BaseException:
        try:
            os.remove(path + ".part")
        except OSError:
            pass
        raise
    digest = (asset.get("digest") or "").lower()
    if digest.startswith("sha256:") and \
            sha.hexdigest() != digest.split(":", 1)[1]:
        try:
            os.remove(path + ".part")
        except OSError:
            pass
        raise ValueError("Checksum mismatch for %s -- download "
                         "discarded, try again." % name)
    os.replace(path + ".part", path)
    if not sys.platform.startswith("win") and \
            not name.lower().endswith((".deb", ".apk", ".dmg", ".zip")):
        try:
            os.chmod(path, 0o755)
        except OSError:
            pass
    return path


def download_sync(dest_dir, result=None, opener=None):
    r = result or check(force=True, opener=opener)
    if not r.get("available"):
        raise ValueError("No newer version available")
    if not r.get("assets"):
        raise ValueError("This platform updates through its store "
                         "(Snap) -- nothing to download here.")
    os.makedirs(dest_dir, exist_ok=True)
    _cancel.clear()
    STATE.update(state="downloading", pct=0, file="", files=[],
                 error="", version=r["latest"], bytes_done=0,
                 bytes_total=sum(a["size"] for a in r["assets"]))
    try:
        files = [_download_one(a, dest_dir, opener=opener)
                 for a in r["assets"]]
    except InterruptedError:
        STATE.update(state="cancelled", error="Download cancelled")
        raise
    except Exception as e:
        STATE.update(state="error", error=str(e)[:200])
        raise
    STATE.update(state="done", pct=100, file=files[0], files=files)
    return dict(STATE)


def start_download(dest_dir, result=None):
    with _lock:
        if STATE["state"] in ("downloading", "cancelling"):
            return dict(STATE)
        STATE.update(state="downloading", pct=0, error="")

    def work():
        try:
            download_sync(dest_dir, result=result)
        except Exception:
            pass

    threading.Thread(target=work, daemon=True,
                     name="app-update-download").start()
    return dict(STATE)


def install_action():
    platform = platform_key()
    g = install_guidance(platform)
    if platform == "snap":
        return {"ok": True, "kind": "snap", "command": g["command"],
                "message": "Run: " + g["command"] +
                           " (Snap also refreshes automatically)."}
    f = STATE.get("file") or ""
    if not f or not os.path.exists(f):
        return {"ok": False, "message": "Download the update first."}
    folder = os.path.dirname(f)
    try:
        if platform == "windows":
            os.startfile(folder)
            return {"ok": True, "kind": "windows", "message": g["body"]}
        if platform == "macos":
            subprocess.Popen(["open", folder])
            return {"ok": True, "kind": "macos", "message": g["body"]}
        if f.lower().endswith(".deb"):
            subprocess.Popen(["xdg-open", f])
            return {"ok": True, "kind": "linux",
                    "message": "Your software center should open the "
                               "package. Install it, then restart "
                               "Tuneget."}
        subprocess.Popen([f], start_new_session=True)
        return {"ok": True, "kind": "linux",
                "message": "New version started. Close this window; "
                           "replace the old file with the downloaded "
                           "one to keep it."}
    except Exception as e:
        return {"ok": False, "message": str(e)[:200]}
