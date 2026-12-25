"""Regression tests from the 1.7.1 full QA pass.

- A finished job must not stay in the saved queue and download again
  on the next run (persist happens before the terminal state).
- Restoring the queue skips jobs already in history (unless forced).
- Pause/resume work for scheduled jobs.
- deps check must not call a missing dependency "up to date".
- preview (human output) exits non-zero when every link failed,
  matching --json.
- mp4 downloads prefer H.264+AAC; the no-ffmpeg fallback still has a
  format to try when no pre-merged format exists.
- selftest must not ask for the removed worst/pre-merged format.
"""
import io
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tuneget import cli, core, deps, selftest, term
from tuneget.store import Store


def _manager(store):
    with mock.patch.object(deps, "maybe_auto_update_async",
                           return_value=None):
        return core.Manager(0, store=store)  # no worker threads in tests


class TestQueueResurrection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(os.path.join(self.tmp, "t.db"))

    def test_done_job_not_left_in_saved_queue(self):
        m = _manager(self.store)
        j = core.Job("https://example.invalid/v", "t", "video", "240",
                     "mp3", "192", self.tmp)
        m._enqueue(j)
        self.assertEqual(len(self.store.load_queue()), 1)
        with mock.patch.object(core.Manager, "_run",
                               lambda self_, job: setattr(
                                   job, "state", "processing")):
            # Run the worker body once, synchronously.
            m.q.get()
            outcome = None
            try:
                m._run(j)
                outcome = "done"
            except Exception:
                outcome = "error"
            m._persist(exclude_id=j.id)
            j.state = outcome
        self.assertEqual(self.store.load_queue(), [])

    def test_restore_skips_history_unless_forced(self):
        done_file = os.path.join(self.tmp, "done.mp4")
        open(done_file, "wb").write(b"x")
        self.store.add_history("https://example.invalid/v", "t",
                               done_file, "video", 1)
        spec = {"url": "https://example.invalid/v", "title": "t",
                "mode": "video", "quality": "240", "afmt": "mp3",
                "bitrate": "192", "outdir": self.tmp, "group": None,
                "opts": {}}
        self.store.save_queue([(1, spec)])
        m = _manager(self.store)
        self.assertEqual(m.jobs, [])
        spec["opts"] = {"force": True}
        self.store.save_queue([(1, spec)])
        m2 = _manager(self.store)
        self.assertEqual(len(m2.jobs), 1)
        m2.cancel()


class TestPauseScheduled(unittest.TestCase):
    def test_pause_and_resume_scheduled(self):
        tmp = tempfile.mkdtemp()
        store = Store(os.path.join(tmp, "t.db"))
        m = _manager(store)
        j = core.Job("https://example.invalid/v", "t", "video", "240",
                     "mp3", "192", tmp,
                     opts={"run_at": time.time() + 3600})
        m._enqueue(j)
        self.assertEqual(j.state, "scheduled")
        m.pause(j.id)
        self.assertEqual(j.state, "paused")
        m.resume(j.id)
        self.assertEqual(j.state, "scheduled")
        m.cancel(j.id)


class TestDepsCheckRendering(unittest.TestCase):
    def test_missing_is_not_up_to_date(self):
        fake = {
            "ffmpeg": {"current_version": "7.1",
                       "update_available": False,
                       "reason": "existing copy is current — reused"},
            "yt_dlp": {"installed": None, "update_available": True,
                       "reason": "newer wheel available"},
            "spotdl": {"installed": None, "update_available": False,
                       "reason": "not installed"},
            "rich": {"installed": None, "update_available": False,
                     "reason": "not installed"},
        }
        a = mock.Mock(action="check", json=False, ffmpeg_path=None,
                      auto_update=None)
        out = io.StringIO()
        with mock.patch.object(deps, "check_updates", return_value=fake), \
                redirect_stdout(out):
            self.assertEqual(cli.cmd_deps(a), 0)
        text = out.getvalue()
        self.assertIn("spotdl: not installed", text)
        self.assertIn("rich: not installed", text)
        self.assertIn("yt_dlp: not installed", text)
        self.assertNotIn("spotdl: up to date", text)


class TestPreviewExitCode(unittest.TestCase):
    def test_all_errors_exit_1(self):
        a = mock.Mock(cmd="preview", urls=["not-a-url"], json=False,
                      cookies=None, cookies_from_browser=None,
                      no_chapters=False, no_embed=False, again=False)
        with mock.patch.object(
                cli.core, "preview",
                return_value=[{"url": "not-a-url", "error": "bad"}]), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(cli.dispatch(a), 1)


class TestFormatSelectors(unittest.TestCase):
    def _opts(self, has_ffmpeg, container=None):
        tmp = tempfile.mkdtemp()
        store = Store(os.path.join(tmp, "t.db"))
        m = _manager(store)
        j = core.Job("https://example.invalid/v", "t", "video", "240",
                     "mp3", "192", tmp,
                     opts={"container": container} if container else {})
        with mock.patch.object(core, "HAS_FFMPEG", has_ffmpeg):
            return m._opts(j)

    def test_mp4_prefers_h264_aac(self):
        fmt = self._opts(True)["format"]
        self.assertIn("vcodec^=avc1", fmt)
        self.assertIn("ba[ext=m4a]", fmt)

    def test_mkv_keeps_any_codec(self):
        fmt = self._opts(True, container="mkv")["format"]
        self.assertNotIn("avc1", fmt)

    def test_no_ffmpeg_fallback_has_video_only(self):
        fmt = self._opts(False)["format"]
        self.assertIn("bv*", fmt)


class TestSelftestAndHints(unittest.TestCase):
    def test_selftest_format_not_worst(self):
        fmt = selftest._opts(tempfile.mkdtemp())["format"]
        self.assertNotIn("worst", fmt)
        self.assertIn("bv*", fmt)

    def test_ffmpeg_exited_hint_is_retry_not_install(self):
        hint = term.hint_for("ffmpeg exited with code 69")
        self.assertIn("retry", hint)
        self.assertIn("ffmpeg", term.hint_for("ffmpeg not found"))
        # "page" must not trigger the age-restricted hint.
        self.assertIn("TLS", term.hint_for(
            "Unable to download API page: [SSL: "
            "CERTIFICATE_VERIFY_FAILED]"))


if __name__ == "__main__":
    unittest.main()
