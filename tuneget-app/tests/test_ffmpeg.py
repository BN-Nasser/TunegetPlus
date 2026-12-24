"""ffmpeg resolution: a binary that exists but does not run must not count.

Regression for the Snap 1.4.0 failure: Best-quality downloads aborted with
"You have requested merging of multiple formats but ffmpeg is not installed"
because the staged Ubuntu ffmpeg was found by shutil.which() yet could not
run under strict confinement, so yt-dlp refused to merge.

Since 1.5.0 ffmpeg is NOT bundled in the package at all: Tuneget asks the
user, installs a verified copy into the user data folder (see deps.py /
test_deps.py), or uses a system/custom ffmpeg. $SNAP/usr/bin/ffmpeg must
therefore never be a candidate.
"""
import os, stat, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tuneget import core


def _script(body):
    fd, path = tempfile.mkstemp(prefix="fake-ffmpeg-")
    with os.fdopen(fd, "w") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


class TestFfmpegRunnable(unittest.TestCase):
    def test_working_ffmpeg_is_runnable(self):
        p = _script('echo "ffmpeg version 7.1 Copyright"')
        self.addCleanup(os.unlink, p)
        self.assertTrue(core._ffmpeg_runnable(p))

    def test_broken_ffmpeg_is_not_runnable(self):
        # Exists and is executable (which() would find it) but fails to run,
        # exactly like a staged ffmpeg with broken libraries in a Snap.
        p = _script('echo "error while loading shared libraries" >&2; exit 127')
        self.addCleanup(os.unlink, p)
        self.assertFalse(core._ffmpeg_runnable(p))

    def test_missing_ffmpeg_is_not_runnable(self):
        self.assertFalse(core._ffmpeg_runnable(None))
        self.assertFalse(core._ffmpeg_runnable("/nonexistent/ffmpeg"))


class TestFfmpegCandidates(unittest.TestCase):
    def test_env_override_wins_and_snap_bundle_is_never_a_candidate(self):
        with tempfile.TemporaryDirectory() as snap:
            bundled = os.path.join(snap, "usr", "bin", "ffmpeg")
            os.makedirs(os.path.dirname(bundled))
            open(bundled, "w").close()
            env = {"TUNEGET_FFMPEG": "/opt/custom/ffmpeg", "SNAP": snap}
            with mock.patch.dict(os.environ, env), \
                 mock.patch.object(core.deps.shutil, "which",
                                   return_value="/usr/bin/ffmpeg"):
                cands = core._ffmpeg_candidates()
                self.assertEqual(cands[0], "/opt/custom/ffmpeg")
                self.assertIn("/usr/bin/ffmpeg", cands)
                self.assertNotIn(bundled, cands)  # not bundled any more

    def test_resolve_skips_broken_candidate(self):
        broken = _script("exit 127")
        good = _script('echo "ffmpeg version 7.1 Copyright"')
        self.addCleanup(os.unlink, broken)
        self.addCleanup(os.unlink, good)
        with mock.patch.object(core.deps, "ffmpeg_candidates",
                               return_value=[(broken, "system"),
                                             (good, "system")]):
            self.assertEqual(core._resolve_ffmpeg(), good)


class TestBaseOpts(unittest.TestCase):
    def test_ffmpeg_location_passed_to_yt_dlp(self):
        if not core.HAS_FFMPEG:
            self.skipTest("no runnable ffmpeg on this machine")
        opts = core._base_opts()
        self.assertEqual(opts.get("ffmpeg_location"), core.FFMPEG_LOCATION)
        self.assertTrue(os.path.isfile(
            os.path.join(core.FFMPEG_LOCATION, "ffmpeg")))

    def test_diagnostics_reports_runnable_ffmpeg(self):
        d = core.diagnostics()
        self.assertEqual(d["ffmpeg"], core.HAS_FFMPEG)
        self.assertEqual(d["ffmpeg_path"], core.FFMPEG_PATH)


if __name__ == "__main__":
    unittest.main()
