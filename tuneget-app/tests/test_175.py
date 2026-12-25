"""1.7.5: themes, tabbed Settings, update notifications, install fixes."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tuneget import deps, updater  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
HTML = open(os.path.join(ROOT, "tuneget-app", "tuneget", "web",
                         "index.html"), encoding="utf-8").read()


class ThemesAndSettingsTabs(unittest.TestCase):
    def test_six_themes_and_accent(self):
        for name in ("graphite", "paper", "midnight", "forest",
                     "plum", "sand"):
            self.assertIn("[data-theme=%s]" % name, HTML)
            self.assertIn("'%s'" % name, HTML)
        self.assertIn("applyAccent", HTML)
        self.assertIn("tg_accent", HTML)
        self.assertIn("tg_theme", HTML)
        self.assertIn('type="color"', HTML)

    def test_settings_tabs(self):
        for tab in ("appearance", "dependencies", "health", "advanced"):
            self.assertIn("'%s'" % tab, HTML)
        self.assertIn("settabs", HTML)
        self.assertIn("settingsHTML", HTML)

    def test_no_duplicated_engine_sidebar(self):
        self.assertNotIn("rail-engine", HTML)
        self.assertNotIn("rail-deps", HTML)
        self.assertIn("rail-status", HTML)
        # Engine detail lives once, in Health.
        self.assertEqual(HTML.count("<b>Engine</b>"), 1)

    def test_update_controls_in_ui(self):
        for needle in ("depsinterval", "depsnotify", "depsbg",
                       "updatebanner", "check_interval_hours",
                       "background_checker", "notify_updates"):
            self.assertIn(needle, HTML)


class UpdateSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(
            os.environ, {"TUNEGET_DEPS_DIR": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_interval_default_and_persist(self):
        self.assertEqual(deps.check_interval_hours(), 24)
        deps.set_update_settings(check_interval_hours_value=6,
                                 notify_updates=False,
                                 background_checker=True)
        self.assertEqual(deps.check_interval_hours(), 6)
        st = deps.status()
        self.assertEqual(st["check_interval_hours"], 6)
        self.assertFalse(st["notify_updates"])
        self.assertTrue(st["background_checker"])

    def test_interval_validation(self):
        with self.assertRaises(deps.DepsError):
            deps.set_update_settings(check_interval_hours_value=5)

    def test_available_only_installed(self):
        result = {
            "ffmpeg": {"update_available": True,
                       "current_version": "6.0"},
            "yt_dlp": {"update_available": True, "installed": None},
            "spotdl": {"update_available": False, "installed": "4.6.0"},
            "rich": {"update_available": True, "installed": "13.9.4"},
        }
        self.assertEqual(updater.available_updates(result),
                         ["ffmpeg", "rich"])

    def test_check_not_due_skips(self):
        deps._update_state(consent=True, last_check=9999999999)
        r = updater.check_and_notify()
        self.assertEqual(r["skipped"], "not-due")

    def test_check_off_skips(self):
        deps.set_update_settings(check_interval_hours_value=0)
        r = updater.check_and_notify()
        self.assertEqual(r["skipped"], "checks-off")

    def test_notify_click_opens_dependencies(self):
        deps._update_state(consent=False, auto_update=False,
                           notify_updates=True, last_check=0)
        fake = {"rich": {"update_available": True,
                         "installed": "13.9.4", "latest": "14.0.0"}}
        with mock.patch.object(deps, "check_updates",
                               return_value=fake), \
                mock.patch.object(updater, "desktop_notify",
                                  return_value=True) as notify:
            r = updater.check_and_notify(force=True)
        self.assertEqual(r["available"], ["rich"])
        notify.assert_called_once()
        self.assertTrue(notify.call_args.kwargs["start_update"])

    def test_snap_checker_honest(self):
        with mock.patch.dict(os.environ, {"SNAP": "/snap/tuneget/x"}):
            st = updater.install_background_checker()
        self.assertFalse(st["installed"])
        self.assertEqual(st["method"], "snap")
        self.assertIn("while the window is open", st["detail"])

    def test_systemd_units_written(self):
        cfg = os.path.join(self.tmp.name, "config")
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg}), \
                mock.patch.object(updater.shutil, "which",
                                  return_value=None), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SNAP", None)
            os.environ.pop("SNAP_USER_DATA", None)
            st = updater._install_systemd_timer(24)
        unit = os.path.join(cfg, "systemd", "user",
                            "tuneget-deps-check.timer")
        self.assertTrue(os.path.isfile(unit))
        self.assertIn("OnUnitActiveSec=24h", open(unit).read())
        self.assertEqual(st["method"], "systemd-user-timer")


class InstallHardening(unittest.TestCase):
    def test_pip_error_picks_real_lines(self):
        out = "Collecting spotdl\nERROR: Could not find a version\n" \
              "note\n" * 20
        self.assertIn("ERROR: Could not", deps._pip_error(out))

    def test_op_lock_reentrant(self):
        with deps._op_lock:
            with deps._op_lock:
                pass


if __name__ == "__main__":
    unittest.main()
