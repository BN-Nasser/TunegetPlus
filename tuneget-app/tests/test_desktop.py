import os, sys, tempfile, types, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tuneget import core, desktop


class FakeWindow:
    def __init__(self, text=""):
        self.loaded_url = None
        self.loaded_html = None
        self.text = text

    def load_url(self, url):
        self.loaded_url = url

    def load_html(self, html):
        self.loaded_html = html

    def evaluate_js(self, _js):
        return self.text


class FakeWebview(types.ModuleType):
    def __init__(self, window=None):
        super().__init__("webview")
        self.created = None
        self.started = None
        self.window = window or FakeWindow()

    def create_window(self, title, url=None, **kw):
        self.created = (title, url, kw)
        return self.window

    def start(self, **kw):
        self.started = kw


class TestDesktopWindow(unittest.TestCase):
    def test_window_config(self):
        fake = FakeWebview()
        with mock.patch.object(desktop, "_load_webview", return_value=fake), \
             mock.patch.object(desktop, "wait_ready", return_value=True), \
             mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TUNEGET_BROWSER", None)
            os.environ.pop("SNAP", None)
            self.assertTrue(desktop.open_desktop_window("http://127.0.0.1:8765"))
        title, url, kw = fake.created
        self.assertEqual(title, "Tuneget")
        self.assertEqual(url, "http://127.0.0.1:8765")
        self.assertEqual((kw["width"], kw["height"]), (1180, 860))
        self.assertEqual(kw["min_size"], (900, 620))
        self.assertEqual(kw["background_color"], "#131417")
        self.assertEqual(fake.started.get("private_mode"), False)
        self.assertIn("storage_path", fake.started)
        self.assertIn("js_api", kw)
        self.assertTrue(callable(fake.started.get("func")))

    def test_fallback_when_backend_missing(self):
        with mock.patch.object(desktop, "_load_webview",
                               side_effect=ImportError("no webview")):
            self.assertFalse(desktop.open_desktop_window("http://127.0.0.1:8765"))
            self.assertFalse(desktop.available())

    def test_browser_env_forces_fallback(self):
        with mock.patch.dict(os.environ, {"TUNEGET_BROWSER": "1"}):
            self.assertFalse(desktop.open_desktop_window("http://127.0.0.1:8765"))

    def test_icon_found_in_repo(self):
        p = desktop.icon_path()
        self.assertTrue(p and os.path.isfile(p))


class TestSnapPortalFix(unittest.TestCase):
    """1.7.1: blank Snap window (portal NotAllowed) must not recur."""

    def test_harden_only_inside_snap(self):
        env = {"SNAP": "/snap/tuneget/current"}
        applied = desktop.harden_snap_env(env)
        self.assertEqual(env["GIO_USE_PROXY_RESOLVER"], "dummy")
        self.assertIn("127.0.0.1", env["no_proxy"])
        self.assertIn("localhost", env["NO_PROXY"])
        self.assertIn("GIO_USE_PROXY_RESOLVER", applied)
        # Idempotent, and a user's explicit resolver is respected.
        self.assertEqual(desktop.harden_snap_env(env), {})
        env2 = {"SNAP": "/snap/x", "GIO_USE_PROXY_RESOLVER": "gnome"}
        desktop.harden_snap_env(env2)
        self.assertEqual(env2["GIO_USE_PROXY_RESOLVER"], "gnome")
        # Outside a snap: untouched.
        env3 = {}
        self.assertEqual(desktop.harden_snap_env(env3), {})
        self.assertEqual(env3, {})

    def test_snapcraft_plugs_network_status_and_dummy_resolver(self):
        import pathlib
        y = (pathlib.Path(__file__).parent.parent.parent
             / "snap" / "snapcraft.yaml").read_text()
        self.assertIn("- network-status", y)
        self.assertIn("GIO_USE_PROXY_RESOLVER: dummy", y)
        self.assertIn('version: "1.7.4"', y)
        self.assertIn("GIO_USE_PROXY_RESOLVER: dummy", y)

    def test_snap_shrink_cleanup_and_xz(self):
        # 1.7.1: deduplicate against base/content snaps + xz, without
        # ever removing the app, PyGObject, typelibs or the icon, and
        # without re-bundling the external heavy libraries.
        import pathlib
        y = (pathlib.Path(__file__).parent.parent.parent
             / "snap" / "snapcraft.yaml").read_text()
        self.assertIn("compression: xz", y)
        self.assertIn("cleanup:", y)
        self.assertIn("after: [tuneget]", y)
        for snap in ("core24", "gnome-46-2404", "gtk-common-themes",
                     "mesa-2404"):
            self.assertIn(snap, y)
        for keep in ("usr/lib/tunegetplus/*",
                     "usr/lib/python3/dist-packages/gi/*",
                     "usr/lib/*/girepository-1.0/*.typelib",
                     "usr/share/icons/hicolor/512x512/apps/tuneget.png"):
            self.assertIn(keep, y)
        for bad in ("spotdl", "yt_dlp", "rich", "ffmpeg"):
            self.assertIn(bad, y)  # named in the forbidden guards
        self.assertIn("extensions: [gnome]", y)
        self.assertIn("icon: tuneget-app/assets/tuneget-icon-512.png", y)

    def test_loading_and_error_pages_are_never_blank(self):
        for html in (desktop.loading_html("http://127.0.0.1:8765"),
                     desktop.error_html("http://127.0.0.1:8765", "boom")):
            self.assertIn("#131417", html)
            self.assertIn("#e8a33d", html)
            self.assertIn("Retry", html)
            self.assertIn("Open in browser", html)
            self.assertIn("127.0.0.1:8765", html)

    def test_not_ready_shows_splash_then_loads(self):
        fake = FakeWebview()
        calls = {"n": 0}

        def ready(url, timeout=8.0, interval=0.15):
            calls["n"] += 1
            return calls["n"] > 1  # first check fails, retry succeeds

        with mock.patch.object(desktop, "_load_webview", return_value=fake), \
             mock.patch.object(desktop, "wait_ready", side_effect=ready), \
             mock.patch.object(desktop, "_watchdog", return_value=None), \
             mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TUNEGET_BROWSER", None)
            os.environ.pop("SNAP", None)
            self.assertTrue(desktop.open_desktop_window("http://127.0.0.1:8765"))
            fake.started["func"]()  # pywebview runs this after GUI start
        title, url, kw = fake.created
        self.assertIsNone(url)
        self.assertIn("Starting", kw["html"])
        self.assertEqual(fake.window.loaded_url, "http://127.0.0.1:8765")

    def test_watchdog_swaps_portal_error_page(self):
        win = FakeWindow(
            "GDBus.Error:org.freedesktop.portal.Error.NotAllowed: "
            "This call is not available inside the sandbox")
        desktop._watchdog(win, "http://127.0.0.1:8765",
                          checks=1, interval=0)
        self.assertIn("could not start", win.loaded_html)
        self.assertIn("Open in browser", win.loaded_html)
        # Real UI text is left alone.
        win2 = FakeWindow("Tuneget  Paste a YouTube or Spotify link  "
                          "Download queue Settings Dependencies")
        desktop._watchdog(win2, "http://127.0.0.1:8765",
                          checks=1, interval=0)
        self.assertIsNone(win2.loaded_html)

    def test_api_retry_and_browser(self):
        api = desktop._Api("http://127.0.0.1:8765")
        api.window = FakeWindow()
        self.assertTrue(api.retry())
        self.assertEqual(api.window.loaded_url, "http://127.0.0.1:8765")
        with mock.patch.object(desktop.webbrowser, "open") as opn:
            self.assertTrue(api.open_in_browser())
            opn.assert_called_once_with("http://127.0.0.1:8765")


class TestFfmpegWiring(unittest.TestCase):
    """ffmpeg_location stays wired into yt-dlp opts; since 1.6.0 ffmpeg
    is NOT bundled in the Snap (user-installed instead, see deps.py)."""

    def test_base_opts_passes_ffmpeg_location(self):
        with mock.patch.object(core, "FFMPEG_LOCATION", "/snap/usr/bin"), mock.patch.object(core, "HAS_FFMPEG", True):
            self.assertEqual(core._base_opts()["ffmpeg_location"], "/snap/usr/bin")

    def test_resolver_never_uses_snap_bundled_copy(self):
        with tempfile.TemporaryDirectory() as snap:
            bindir = os.path.join(snap, "usr", "bin")
            os.makedirs(bindir)
            ff = os.path.join(bindir, "ffmpeg")
            open(ff, "w").write("#!/bin/sh\necho 'ffmpeg version 7.0'\n")
            os.chmod(ff, 0o755)
            with mock.patch.dict(os.environ, {"SNAP": snap}):
                os.environ.pop("TUNEGET_FFMPEG", None)
                self.assertNotEqual(core._resolve_ffmpeg(), ff)
                self.assertNotIn(ff, core._ffmpeg_candidates())


class TestIconLaunch(unittest.TestCase):
    """1.7.2: clicking the Snap icon must open the window.

    Root cause of the 1.7.1 failure: the desktop file said
    "Exec=tuneget ui", snapd rewrote it to /snap/bin/tuneget keeping
    the "ui" argument, and the app command already is "bin/tuneget
    ui" -- so the CLI received "ui ui", argparse exited with code 2,
    and Terminal=false hid it. The icon silently did nothing while
    tuneget.tg worked.
    """

    def _snapcraft(self):
        import pathlib
        return (pathlib.Path(__file__).parent.parent.parent
                / "snap" / "snapcraft.yaml").read_text()

    def test_snap_desktop_exec_has_no_duplicate_ui(self):
        y = self._snapcraft()
        self.assertIn("command: bin/tuneget ui", y)  # baked-in ui
        self.assertIn("Exec=tuneget|", y)  # sed writes exactly this
        self.assertNotIn("Exec=tuneget ui|", y)
        self.assertIn("grep -qx 'Exec=tuneget'", y)  # build guard

    def test_cleanup_protects_all_typelibs(self):
        y = self._snapcraft()
        self.assertIn("usr/lib/*/girepository-1.0/*.typelib", y)
        for tl in ("Gtk-3.0", "WebKit2-4.1", "Gdk-3.0", "Gio-2.0"):
            self.assertIn(tl, y)  # named in the build guard

    def test_cli_collapses_duplicate_ui(self):
        from tuneget import cli
        from tuneget import server
        with mock.patch.object(server, "serve", return_value=0) as srv:
            self.assertEqual(cli.main(["ui", "ui"]), 0)
            srv.assert_called_once()
            self.assertEqual(cli.main(["ui"]), 0)

    def test_missing_deps_still_open_window(self):
        # ffmpeg/yt-dlp missing must not block the window: the user
        # installs dependencies from inside the app (Settings >
        # Dependencies / first-run consent).
        from tuneget import deps
        fake = FakeWebview()
        missing = {"ffmpeg": {"found": False}, "yt_dlp": {"found": False}}
        with mock.patch.object(desktop, "_load_webview", return_value=fake), \
             mock.patch.object(desktop, "wait_ready", return_value=True), \
             mock.patch.object(deps, "status", return_value=missing), \
             mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TUNEGET_BROWSER", None)
            os.environ.pop("SNAP", None)
            self.assertTrue(
                desktop.open_desktop_window("http://127.0.0.1:8765"))
        self.assertEqual(fake.created[1], "http://127.0.0.1:8765")

    def test_backend_failure_is_logged_not_silent(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch("tuneget.store.data_dir", return_value=d):
            path = desktop.log_launch_failure("boom", "http://127.0.0.1:8765")
            self.assertTrue(path and os.path.isfile(path))
            self.assertIn("boom", open(path).read())

    def test_webview_start_crash_falls_back(self):
        fake = FakeWebview()
        fake.start = mock.Mock(side_effect=RuntimeError("no display"))
        with mock.patch.object(desktop, "_load_webview", return_value=fake), \
             mock.patch.object(desktop, "wait_ready", return_value=True), \
             mock.patch.object(desktop, "log_launch_failure") as log, \
             mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TUNEGET_BROWSER", None)
            os.environ.pop("SNAP", None)
            self.assertFalse(
                desktop.open_desktop_window("http://127.0.0.1:8765"))
            log.assert_called()


if __name__ == "__main__":
    unittest.main()
