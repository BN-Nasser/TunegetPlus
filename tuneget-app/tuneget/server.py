import json, os, shutil, subprocess, sys, threading, time, urllib.parse, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import APP_NAME, __version__, core, deps, update, updater

WEB = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(__file__)), "tuneget", "web") \
    if getattr(sys, "_MEIPASS", None) else os.path.join(os.path.dirname(__file__), "web")
MGR = SUBS = None


def open_folder(path):
    path = path if os.path.isdir(path) else os.path.dirname(path)
    if sys.platform.startswith("win"):
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def open_window(url):
    """App-style window (no tabs/address bar) when Chrome/Edge/Chromium exists, else the default browser."""
    cands = ["google-chrome", "chromium", "chromium-browser", "microsoft-edge", "chrome", "msedge"]
    if sys.platform.startswith("win"):
        for base in (os.environ.get("PROGRAMFILES", ""), os.environ.get("PROGRAMFILES(X86)", ""), os.environ.get("LOCALAPPDATA", "")):
            for rel in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
                f = os.path.join(base, rel)
                if os.path.exists(f):
                    cands.insert(0, f)
    for c in cands:
        exe = c if os.path.isabs(c) else shutil.which(c)
        if exe and os.path.exists(exe):
            subprocess.Popen([exe, f"--app={url}", "--window-size=1100,860"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    webbrowser.open(url)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith("/api/thumb"):
            # Serve thumbnails through the local server so they always render,
            # even when the CDN is blocked/slow in the user's browser.
            u = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("u", [""])[0]
            host = urllib.parse.urlparse(u).hostname or ""
            if not (host.endswith(".ytimg.com") or host.endswith(".scdn.co") or host.endswith(".spotifycdn.com")):
                return self._send(403, {"error": "thumbnail host not allowed"})
            try:
                req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=15) as r:
                    body, ctype = r.read(), r.headers.get_content_type()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers(); self.wfile.write(body); return
            except Exception as e:
                return self._send(502, {"error": str(e)[:200]})
        if self.path == "/api/state":
            return self._send(200, {"jobs": MGR.snapshot(), "update": update.STATE})
        if self.path == "/api/config":
            core.refresh_ffmpeg()
            return self._send(200, {"app": APP_NAME, "version": __version__, "outdir": core.default_dir(),
                                    "spotify_outdir": core.get_spotify_base_dir(),
                                    "ffmpeg": core.HAS_FFMPEG, "video_q": core.VIDEO_QUALITIES,
                                    "audio_fmt": core.AUDIO_FORMATS, "bitrates": core.AUDIO_BITRATES,
                                    "deps": _deps_status(),
                                    "app_update": update.status()})
        if self.path == "/api/deps":
            return self._send(200, _deps_status())
        if self.path == "/api/history":
            return self._send(200, {"items": MGR.store.history()})
        if self.path.startswith("/api/update/check"):
            q = urllib.parse.parse_qs(
                urllib.parse.urlparse(self.path).query)
            force = q.get("force", ["0"])[0] in ("1", "true")
            r = update.check(force=force)
            r["should_prompt"] = update.should_prompt(r)
            r["settings"] = update.settings()
            return self._send(200, r)
        if self.path == "/api/update/status":
            return self._send(200, update.status())
        if self.path in ("/icon.svg", "/favicon.ico"):
            f = os.path.join(WEB, "icon.svg")
            return self._send(200, open(f, "rb").read() if os.path.exists(f) else b"", "image/svg+xml")
        if self.path == "/api/selftest":
            return self._send(200, ST)
        if self.path == "/api/diagnostics":
            return self._send(200, core.diagnostics())
        if self.path == "/api/subs":
            return self._send(200, {"items": SUBS.list()})
        if self.path in ("/", "/index.html"):
            html = open(os.path.join(WEB, "index.html"), encoding="utf-8").read().replace("__APP__", APP_NAME)
            return self._send(200, html.encode(), "text/html")
        self._send(404, {"error": "not found"})

    def do_POST(self):
        host = self.headers.get("Host", "")
        if not host.startswith(("127.0.0.1", "localhost")):
            return self._send(403, {"error": "forbidden"})
        n = int(self.headers.get("Content-Length") or 0)
        d = json.loads(self.rfile.read(n) or b"{}")
        try:
            return self._route(d)
        except Exception as e:
            return self._send(422, {"error": str(e)[:300]})

    def _route(self, d):
        p, S = self.path, self._send
        if p in ("/api/deps/install", "/api/deps/update",
                 "/api/deps/check"):
            # Always background: the click is consent, but checking /
            # downloading / staging must never block the UI or a running
            # download. Existing current copies are reused (no download);
            # the ffmpeg swap waits for an idle moment.
            if deps.STATE.get("state") in ("checking", "downloading",
                                           "installing"):
                return S(200, _deps_status())
            busy = lambda: MGR is not None and any(  # noqa: E731
                j["state"] in ("downloading", "processing")
                for j in MGR.snapshot())
            def work():
                try:
                    if p == "/api/deps/install":
                        what = d.get("what") or []
                        if what == ["spotdl"]:
                            deps.install_spotdl(background=True)
                        elif what == ["rich"]:
                            deps.install_rich(background=True)
                        elif what == ["yt-dlp"]:
                            deps.install_yt_dlp(background=True)
                        elif what == ["ffprobe"]:
                            deps.install_ffprobe(background=True)
                        elif what == ["remove-ffprobe"]:
                            deps.remove_managed_ffprobe()
                        else:
                            deps.install_all(
                                busy=busy, background=True,
                                include_spotdl="spotdl" in what)
                    elif p == "/api/deps/update":
                        deps.update_all(busy=busy, background=True)
                    else:
                        deps.check_updates(background=True)
                    deps._pending_watcher(busy)
                except Exception:
                    pass  # error is in deps.STATE for the UI
                core.refresh_ffmpeg(force=True)
            threading.Thread(target=work, daemon=True,
                             name="deps-background").start()
            return S(200, _deps_status())
        if p == "/api/deps/decline":
            deps.decline(d.get("what") or "ffmpeg")
            return S(200, _deps_status())
        if p == "/api/deps/settings":
            deps.set_update_settings(
                auto_update=d.get("auto_update"),
                check_interval_hours_value=d.get("check_interval_hours"),
                notify_updates=d.get("notify_updates"),
                background_checker=d.get("background_checker"))
            if d.get("background_checker") is False:
                updater.remove_background_checker()
            elif d.get("background_checker") or \
                    d.get("check_interval_hours") is not None:
                if deps.load_state().get("background_checker") \
                        is not False:
                    updater.install_background_checker(
                        d.get("check_interval_hours"))
            return S(200, _deps_status())
        if p == "/api/deps/custom":
            if d.get("kind") == "spotdl":
                r = deps.set_custom_spotdl(d.get("path") or "")
                return S(200, {"ok": True, **r, "deps": deps.status()})
            r = deps.set_custom_ffmpeg(d.get("path") or "")
            core.refresh_ffmpeg(force=True)
            return S(200, {"ok": True, **r, "deps": deps.status()})
        if p == "/api/add":
            opts = {k: d[k] for k in ("format_id", "subs", "split_chapters", "ratelimit_kbps", "run_at", "force", "sponsorblock", "filename_template", "proxy", "concurrent_fragments", "trim") if d.get(k)}
            # Spotify organization: per-playlist editable folder names.
            for k in ("spotify_items", "folder_name", "folder_names"):
                if d.get(k):
                    opts[k] = d[k]
            return S(200, MGR.add(d.get("urls") or [], d.get("mode", "video"), d.get("quality", "best"), d.get("afmt", "mp3"),
                                  str(d.get("bitrate", "192")), d.get("outdir") or None, **opts))
        if p == "/api/spotify/base-folder":
            # Chosen first in the Spotify tab; persisted across restarts.
            return S(200, {"ok": True,
                           "spotify_outdir": core.set_spotify_base_dir(
                               d.get("path") or d.get("spotify_outdir") or "")})
        if p == "/api/spotify/rename-folder":
            # Works before, during (pending until the current track
            # finishes) and after downloading.
            return S(200, MGR.rename_group_folder(
                d.get("folder_name") or d.get("folder") or "",
                group=d.get("group"), outdir=d.get("outdir")))
        if p == "/api/update/download":
            return S(200, update.start_download(
                os.path.join(core.default_dir(), "updates")))
        if p == "/api/update/cancel":
            return S(200, update.cancel_download())
        if p == "/api/update/install":
            return S(200, update.install_action())
        if p == "/api/update/settings":
            try:
                update.set_settings(
                    auto_check=d.get("auto_check"),
                    check_interval_hours=d.get("check_interval_hours"),
                    notify=d.get("notify"))
            except Exception as e:
                return S(422, {"error": str(e)[:200]})
            return S(200, update.status())
        if p == "/api/update/remind":
            act = d.get("action")
            if act == "skip":
                update.skip_version(d.get("version") or
                                    (update.cached_result() or {})
                                    .get("latest", ""))
            elif act == "clear":
                update.clear_skip()
            else:
                update.remind_later(int(d.get("hours") or 24))
            return S(200, update.status())
        if p == "/api/update/open":
            f = update.STATE.get("file")
            if f and os.path.exists(f):
                import subprocess
                if sys.platform.startswith("win"):
                    os.startfile(os.path.dirname(f))
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", os.path.dirname(f)])
                else:
                    subprocess.Popen(["xdg-open", os.path.dirname(f)])
            return S(200, {"ok": bool(f)})
        if p == "/api/selftest":
            if ST.get("running"):
                return S(200, ST)
            ST.update(running=True, results=[], current="", started=time.time())
            def work():
                from . import selftest
                def prog(n, st, m):
                    ST["current"] = n if st == "running" else ""
                    if st != "running":
                        ST["results"].append({"name": n, "status": st, "message": m})
                try:
                    selftest.run(prog)
                finally:
                    ST["running"] = False
            threading.Thread(target=work, daemon=True).start()
            return S(200, ST)
        if p == "/api/preview":
            return S(200, {"items": core.preview(d.get("urls") or [])})
        if p == "/api/analyze":
            return S(200, core.analyze(d["url"]))
        if p == "/api/search":
            return S(200, {"items": core.search_youtube(d["q"])})
        if p == "/api/import":
            urls, res = core.parse_import_list(d.get("content", ""))
            opts = {k: d[k] for k in ("run_at", "ratelimit_kbps", "sponsorblock", "filename_template", "proxy", "concurrent_fragments", "trim") if d.get(k)}
            r = MGR.add(urls, d.get("mode", "video"), d.get("quality", "best"), d.get("afmt", "mp3"),
                        str(d.get("bitrate", "192")), d.get("outdir") or None, **opts) if urls else {"added": [], "errors": [], "skipped": []}
            return S(200, {"total": len(res), "queued": len(r["added"]), "invalid": sum(x["status"] == "invalid" for x in res),
                           "results": res, "errors": r["errors"], "skipped": r["skipped"]})
        if p == "/api/cancel":
            MGR.cancel(d.get("id")); return S(200, {})
        if p == "/api/pause":
            MGR.pause(d["id"]); return S(200, {})
        if p == "/api/resume":
            MGR.resume(d["id"]); return S(200, {})
        if p == "/api/retry":
            MGR.retry(d["id"]); return S(200, {})
        if p == "/api/clear":
            MGR.clear_finished(); return S(200, {})
        if p == "/api/history/clear":
            MGR.store.clear_history(); return S(200, {})
        if p == "/api/subs/add":
            return S(200, SUBS.add(d["url"], d.get("interval", 3600), d.get("mode", "video"), d.get("quality", "best"), d.get("afmt", "mp3")))
        if p == "/api/subs/remove":
            SUBS.remove(d["id"]); return S(200, {})
        if p == "/api/subs/check":
            rows = [r for r in MGR.store.q("SELECT * FROM subs WHERE id=?", (d["id"],))]
            return S(200, {"new": SUBS.check(rows[0]) if rows else []})
        if p == "/api/media-refresh":
            return S(200, core.refresh_media_server(d["kind"]))
        if p == "/api/open-folder":
            open_folder(d["path"]); return S(200, {})
        if p == "/api/settings":
            for k in ("cookies_file", "cookies_browser", "ratelimit", "embed", "chapters", "skip_known", "proxy", "spotify_outdir"):
                if k in d:
                    core.SETTINGS[k] = d[k] or None if k not in ("embed", "chapters", "skip_known") else bool(d[k])
            core.save_settings(); return S(200, core.SETTINGS)
        S(404, {"error": "not found"})


ST = {"running": False, "results": [], "current": ""}


def _deps_status():
    st = deps.status()
    st["checker"] = updater.checker_status()
    st["update_summary"] = deps.load_state().get("last_update_summary")
    return st


def serve(port=8765, open_browser=True, use_window=True, initial_hash=""):
    """Serve the UI. By default it opens in Tuneget's own desktop window;
    the browser is only a fallback (or with --browser)."""
    global MGR, SUBS
    MGR = core.Manager()
    SUBS = core.Subscriptions(MGR)
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), H)  # local only
    except OSError:
        # Port taken (e.g. an older Tuneget still running): take a free
        # local port instead of crashing before any window appears.
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        print(f"{APP_NAME}: port {port} busy, using "
              f"{srv.server_address[1]} instead.")
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    updater.start_periodic(
        busy=lambda: any(j["state"] in ("downloading", "processing")
                         for j in MGR.snapshot()))
    if initial_hash:
        url = url + "/" + initial_hash
    if open_browser and use_window:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        from .desktop import open_desktop_window
        print(f"{APP_NAME} desktop window opening…  (server at {url})")
        if open_desktop_window(url):  # blocks until the window closes
            srv.shutdown()
            return 0
        # No desktop backend: fall through to the browser, server running.
        try:
            open_window(url)
        except Exception as e:
            from .desktop import log_launch_failure
            log_launch_failure(f"browser fallback failed ({e})", url)
        print(f"{APP_NAME} running at {url}  (Ctrl+C to stop)")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        return 0
    print(f"{APP_NAME} running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.6, lambda: open_window(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
