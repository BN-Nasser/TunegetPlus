import os, sys, tempfile, types, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tuneget import core, desktop


class FakeWebview(types.ModuleType):
    def __init__(self):
        super().__init__("webview")
        self.created = None
        self.started = None

    def create_window(self, title, url, **kw):
        self.created = (title, url, kw)

    def start(self, **kw):
        self.started = kw


class TestDesktopWindow(unittest.TestCase):
    def test_window_config(self):
        fake = FakeWebview()
        with mock.patch.object(desktop, "_load_webview", return_value=fake), \
             mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TUNEGET_BROWSER", None)
            self.assertTrue(desktop.open_desktop_window("http://127.0.0.1:8765"))
        title, url, kw = fake.created
        self.assertEqual(title, "Tuneget")
        self.assertEqual(url, "http://127.0.0.1:8765")
        self.assertEqual((kw["width"], kw["height"]), (1180, 860))
        self.assertEqual(kw["min_size"], (900, 620))
        self.assertEqual(kw["background_color"], "#131417")
        self.assertEqual(fake.started.get("private_mode"), False)
        self.assertIn("storage_path", fake.started)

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


if __name__ == "__main__":
    unittest.main()
