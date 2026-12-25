import os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tuneget import core


class FakeYoutubeDL:
    """Records every opts dict; fails while cookie opts are present
    (or always, when fail_always is set)."""
    calls = []
    fail_always = False

    def __init__(self, opts):
        self.opts = opts
        FakeYoutubeDL.calls.append(opts)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=True):
        has_cookies = "cookiefile" in self.opts or "cookiesfrombrowser" in self.opts
        if FakeYoutubeDL.fail_always or has_cookies:
            raise RuntimeError("ERROR: video unavailable with cookies")
        return {"title": "t", "ext": "mp4"}

    def prepare_filename(self, info):
        return os.path.join(tempfile.gettempdir(), "tuneget-test.mp4")


class TestCookieFallback(unittest.TestCase):
    def setUp(self):
        self.mgr = core.Manager.__new__(core.Manager)
        self.tmp = tempfile.mkdtemp()
        FakeYoutubeDL.calls = []
        FakeYoutubeDL.fail_always = False
        self.saved = dict(core.SETTINGS)

    def tearDown(self):
        core.SETTINGS.update(self.saved)

    def job(self):
        return core.Job("https://youtube.com/watch?v=jNQXAC9IVRw", "t",
                        "video", "720", "mp3", "192", self.tmp)

    def run_job(self, j):
        with mock.patch.object(core.yt_dlp, "YoutubeDL", FakeYoutubeDL, create=True):
            self.mgr._run(j)

    def test_cookie_failure_retries_once_without_cookies(self):
        core.SETTINGS["cookies_browser"] = "chrome"
        j = self.job()
        self.run_job(j)
        self.assertEqual(len(FakeYoutubeDL.calls), 2)
        self.assertIn("cookiesfrombrowser", FakeYoutubeDL.calls[0])
        self.assertNotIn("cookiesfrombrowser", FakeYoutubeDL.calls[1])
        self.assertNotIn("cookiefile", FakeYoutubeDL.calls[1])
        self.assertEqual(j.state, "processing")
        self.assertEqual(j.pct, 100.0)

    def test_both_attempts_fail_raises_job_error(self):
        core.SETTINGS["cookies_file"] = "/tmp/cookies.txt"
        FakeYoutubeDL.fail_always = True
        j = self.job()
        with self.assertRaises(RuntimeError):
            self.run_job(j)
        self.assertEqual(len(FakeYoutubeDL.calls), 2)

    def test_no_cookies_single_attempt(self):
        core.SETTINGS["cookies_file"] = None
        core.SETTINGS["cookies_browser"] = None
        FakeYoutubeDL.fail_always = True
        j = self.job()
        with self.assertRaises(RuntimeError):
            self.run_job(j)
        self.assertEqual(len(FakeYoutubeDL.calls), 1)


if __name__ == "__main__":
    unittest.main()
