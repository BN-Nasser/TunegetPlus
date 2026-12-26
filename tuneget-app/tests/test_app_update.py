"""1.7.6: in-app update (desktop) -- semver, assets, state, download."""
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tuneget import cli, deps, update, updater  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")


def fake_opener(payloads):
    """payloads: url -> bytes. Returns an urlopen-like callable."""
    class Resp(io.BytesIO):
        def __init__(self, data):
            super().__init__(data)
            self.headers = {"Content-Length": str(len(data))}
        def __enter__(self):
            return self
        def __exit__(self, *a):
            self.close()
    def open_fn(req, timeout=10):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url not in payloads:
            raise OSError("no fake payload for " + url)
        return Resp(payloads[url])
    return open_fn


RELEASE = {
    "tag_name": "v1.8.0", "name": "Tuneget 1.8.0",
    "body": "## New\n- Faster downloads",
    "published_at": "2026-12-27T00:00:00Z",
    "html_url": "https://github.com/BN-Nasser/TunegetPlus/releases/v1.8.0",
    "assets": [
        {"name": "tuneget.exe", "size": 100,
         "browser_download_url": "https://x/tuneget.exe"},
        {"name": "tg.exe", "size": 90,
         "browser_download_url": "https://x/tg.exe"},
        {"name": "tunegetplus_1.8.0_amd64.deb", "size": 80,
         "browser_download_url": "https://x/t.deb"},
        {"name": "tuneget-1.8.0.apk", "size": 70,
         "browser_download_url": "https://x/t.apk"},
    ],
}


class TestSemver(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(update.is_newer("1.8.0", "1.7.6"))
        self.assertTrue(update.is_newer("v1.7.7", "1.7.6"))
        self.assertFalse(update.is_newer("1.7.6", "1.7.6"))
        self.assertFalse(update.is_newer("1.4.0", "1.7.6"))
        self.assertTrue(update.is_newer("1.8.0", "1.8.0-beta.2"))
        self.assertTrue(update.is_newer("1.8.0-beta.2", "1.8.0-beta"))
        self.assertFalse(update.is_newer("garbage", "1.7.6"))


class TestAssets(unittest.TestCase):
    def test_windows_gets_both_exes(self):
        picked = update.select_assets(RELEASE["assets"], "windows")
        self.assertEqual([a["name"] for a in picked],
                         ["tuneget.exe", "tg.exe"])

    def test_linux_prefers_deb(self):
        picked = update.select_assets(RELEASE["assets"], "linux")
        self.assertEqual(picked[0]["name"], "tunegetplus_1.8.0_amd64.deb")

    def test_snap_no_download_but_available(self):
        r = update.parse_release(RELEASE, platform="snap",
                                 current="1.7.6")
        self.assertEqual(r["assets"], [])
        self.assertTrue(r["available"])
        self.assertIn("snap refresh", r["guidance"]["command"])

    def test_android_apk(self):
        picked = update.select_assets(RELEASE["assets"], "android")
        self.assertEqual(picked[0]["name"], "tuneget-1.8.0.apk")

    def test_newer_without_asset(self):
        rel = dict(RELEASE, assets=[])
        r = update.parse_release(rel, platform="linux", current="1.7.6")
        self.assertFalse(r["available"])
        self.assertTrue(r["newer_without_asset"])

    def test_legacy_latest_json(self):
        r = update.parse_release(
            {"version": "1.8.0", "notes": "hi",
             "windows_url": "https://x/tuneget.exe",
             "tg_url": "https://x/tg.exe"},
            platform="windows", current="1.7.6")
        self.assertTrue(r["available"])
        self.assertEqual(len(r["assets"]), 2)


class TestCheckAndPrompt(unittest.TestCase):
    def setUp(self):
        self._old_home = os.environ.get("TUNEGET_HOME")
        os.environ["TUNEGET_HOME"] = tempfile.mkdtemp(
            prefix="tg-upd-test-")
        deps._update_state(app_last_check=0, app_update_cache=None,
                           app_skipped_version="", app_remind_after=0,
                           app_auto_check=True,
                           app_check_interval_hours=24)

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("TUNEGET_HOME", None)
        else:
            os.environ["TUNEGET_HOME"] = self._old_home

    def test_check_caches_and_prompts(self):
        opener = fake_opener({update.RELEASES_API:
                              json.dumps(RELEASE).encode()})
        r = update.check(force=True, opener=opener, platform="linux")
        self.assertTrue(r["available"])
        self.assertEqual(r["latest"], "1.8.0")
        self.assertTrue(update.should_prompt(r))
        # cached within interval: no network needed
        r2 = update.check(opener=fake_opener({}), platform="linux")
        self.assertTrue(r2["available"])

    def test_skip_and_remind(self):
        r = update.parse_release(RELEASE, platform="linux",
                                 current="1.7.6")
        update.skip_version("1.8.0")
        self.assertFalse(update.should_prompt(r))
        update.clear_skip()
        self.assertTrue(update.should_prompt(r))
        update.remind_later(24)
        self.assertFalse(update.should_prompt(r))
        self.assertTrue(update.should_prompt(
            r, now=time.time() + 25 * 3600))
        update.clear_skip()

    def test_offline_silent(self):
        def boom(req, timeout=10):
            raise OSError("offline")
        r = update.check(force=True, opener=boom, platform="linux")
        self.assertFalse(r["ok"])  # no cache yet in this state reset
        self.assertIn("error", r)

    def test_settings_validation(self):
        update.set_settings(check_interval_hours=6, auto_check=False)
        s = update.settings()
        self.assertEqual(s["check_interval_hours"], 6)
        self.assertFalse(s["auto_check"])
        with self.assertRaises(ValueError):
            update.set_settings(check_interval_hours=5)
        update.set_settings(check_interval_hours=24, auto_check=True)


class TestDownload(unittest.TestCase):
    def test_download_progress_and_checksum(self):
        data = b"x" * 5000
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        rel = {"tag_name": "v1.8.0", "body": "", "assets": [
            {"name": "tunegetplus_1.8.0_amd64.deb", "size": len(data),
             "digest": digest,
             "browser_download_url": "https://x/t.deb"}]}
        r = update.parse_release(rel, platform="linux", current="1.7.6")
        with tempfile.TemporaryDirectory() as d:
            st = update.download_sync(
                d, result=r, opener=fake_opener({"https://x/t.deb": data}))
            self.assertEqual(st["state"], "done")
            self.assertEqual(st["pct"], 100)
            self.assertTrue(os.path.exists(st["file"]))

    def test_checksum_mismatch_discards(self):
        rel = {"tag_name": "v1.8.0", "body": "", "assets": [
            {"name": "t.deb", "size": 3, "digest": "sha256:" + "0" * 64,
             "browser_download_url": "https://x/t.deb"}]}
        r = update.parse_release(rel, platform="linux", current="1.7.6")
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                update.download_sync(
                    d, result=r,
                    opener=fake_opener({"https://x/t.deb": b"abc"}))
            self.assertEqual(os.listdir(d), [])
            self.assertEqual(update.STATE["state"], "error")

    def test_cancel(self):
        update.cancel_download()
        self.assertTrue(update._cancel.is_set())
        update._cancel.clear()


class TestWiring(unittest.TestCase):
    def test_deep_link(self):
        self.assertEqual(update.deep_link_fragment(),
                         "#tab=settings&settings=updates&appupdate=1")
        self.assertTrue(hasattr(updater, "open_app_update_ui"))
        self.assertTrue(hasattr(updater, "check_app_and_notify"))

    def test_cli_parser(self):
        a = cli.build_parser().parse_args(["update", "check", "--json"])
        self.assertEqual((a.cmd, a.action), ("update", "check"))
        a = cli.build_parser().parse_args(
            ["ui", "--tab", "settings", "--settings-tab", "updates",
             "--app-update"])
        self.assertTrue(a.app_update)
        self.assertIn("update", cli.COMMANDS)

    def test_ui_has_update_tab_and_modal(self):
        html = open(os.path.join(
            ROOT, "tuneget-app/tuneget/web/index.html"),
            encoding="utf-8").read()
        for needle in ("'updates','Updates'", "appUpdateHTML",
                       "updOpen", "Skip this version", "updCancel",
                       "Install / restart", "check_interval_hours",
                       "/api/update/download", "appupdate"):
            self.assertIn(needle, html)


if __name__ == "__main__":
    unittest.main()
