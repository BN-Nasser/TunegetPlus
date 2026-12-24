"""External dependency manager (deps.py): consent, verified user-level
install, atomic swap + rollback, auto-update, and the no-ffmpeg fallback.

All network access is faked with an opener; archives are built locally.
"""
import hashlib
import io
import json
import os
import stat
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tuneget import core, deps


def _fake_bin(name, version="7.1"):
    return ("#!/bin/sh\necho \"%s version %s Copyright\"\n"
            % (name, version)).encode()


def _ffmpeg_tar(version="7.1", extra_members=None):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as t:
        for name in ("ffmpeg", "ffprobe"):
            data = _fake_bin(name, version)
            info = tarfile.TarInfo("ffmpeg-N/bin/" + name)
            info.size = len(data)
            info.mode = 0o755
            t.addfile(info, io.BytesIO(data))
        # junk that must be ignored
        data = b"junk"
        info = tarfile.TarInfo("ffmpeg-N/bin/ffplay")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
        for name, data in (extra_members or {}).items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _offer(payload, tag="autobuild-test"):
    return {"url": "https://example.invalid/ffmpeg.tar.xz",
            "file": "ffmpeg.tar.xz", "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "tag": tag, "source": "test", "dest": deps.managed_ffmpeg_dir(),
            "platform": "linux-x64"}


def _opener(payload):
    def open_(req, timeout=None):
        return io.BytesIO(payload)
    return open_


class DepsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ,
                              {"TUNEGET_DEPS_DIR": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        # isolate from the host ffmpeg unless a test says otherwise
        for k in ("TUNEGET_FFMPEG", "SNAP_USER_DATA"):
            os.environ.pop(k, None)


class TestDiscovery(DepsTestCase):
    def test_system_ffmpeg_found_via_path_and_probed(self):
        bindir = os.path.join(self.tmp.name, "sysbin")
        os.makedirs(bindir)
        for name in ("ffmpeg", "ffprobe"):
            p = os.path.join(bindir, name)
            with open(p, "wb") as f:
                f.write(_fake_bin(name, "6.0"))
            os.chmod(p, 0o755)
        with mock.patch.object(deps.shutil, "which",
                               side_effect=lambda n: os.path.join(bindir, n)):
            r = deps.resolve_ffmpeg()
        self.assertEqual(r["source"], "system")
        self.assertEqual(r["version"], "6.0")
        self.assertTrue(r["ffprobe"].endswith("ffprobe"))

    def test_missing_ffmpeg_needs_consent_until_declined(self):
        with mock.patch.object(deps.shutil, "which", return_value=None), \
             mock.patch.object(deps, "_known_locations", return_value=[]), \
             mock.patch.object(deps, "platform_key",
                               return_value="linux-x64"):
            st = deps.status()
            self.assertFalse(st["ffmpeg"]["found"])
            self.assertTrue(st["needs_consent"])
            self.assertGreater(st["ffmpeg"]["install_offer"]["size"], 10**7)
            deps.decline()  # user said Later
            st = deps.status()
            self.assertFalse(st["needs_consent"])
            self.assertTrue(st["declined"])

    def test_custom_path_must_actually_run(self):
        bad = os.path.join(self.tmp.name, "ffmpeg")
        with open(bad, "w") as f:
            f.write("#!/bin/sh\nexit 127\n")
        os.chmod(bad, 0o755)
        with self.assertRaises(deps.DepsError):
            deps.set_custom_ffmpeg(bad)
        good = os.path.join(self.tmp.name, "good-ffmpeg")
        with open(good, "wb") as f:
            f.write(_fake_bin("ffmpeg", "7.0"))
        os.chmod(good, 0o755)
        self.assertEqual(deps.set_custom_ffmpeg(good)["version"], "7.0")


class TestInstall(DepsTestCase):
    def test_install_ffmpeg_atomic_and_resolvable(self):
        payload = _ffmpeg_tar("7.1")
        r = deps.install_ffmpeg(_offer(payload), opener=_opener(payload))
        self.assertEqual(r["source"], "managed")
        self.assertEqual(r["version"], "7.1")
        self.assertTrue(os.access(r["path"], os.X_OK))
        self.assertTrue(r["ffprobe"])
        # ffplay junk was not extracted; archive cleaned up
        self.assertFalse(os.path.exists(
            os.path.join(os.path.dirname(r["path"]), "ffplay")))
        self.assertTrue(deps.load_state()["consent"])

    def test_checksum_mismatch_installs_nothing(self):
        payload = _ffmpeg_tar()
        offer = _offer(payload)
        offer["sha256"] = "0" * 64
        with self.assertRaises(deps.DepsError):
            deps.install_ffmpeg(offer, opener=_opener(payload))
        self.assertFalse(os.path.isdir(
            os.path.join(self.tmp.name, "ffmpeg", "current")))

    def test_download_failure_keeps_previous(self):
        payload = _ffmpeg_tar("7.1")
        deps.install_ffmpeg(_offer(payload), opener=_opener(payload))

        def boom(req, timeout=None):
            raise OSError("network down")
        with self.assertRaises(deps.DepsError):
            deps.install_ffmpeg(_offer(_ffmpeg_tar("7.2")), opener=boom)
        r = deps.resolve_ffmpeg()
        self.assertEqual(r["version"], "7.1")  # previous still works

    def test_broken_new_copy_rolls_back(self):
        payload = _ffmpeg_tar("7.1")
        deps.install_ffmpeg(_offer(payload), opener=_opener(payload))
        # new archive whose ffmpeg does not run
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:xz") as t:
            for name in ("ffmpeg", "ffprobe"):
                data = b"#!/bin/sh\nexit 127\n"
                info = tarfile.TarInfo("x/bin/" + name)
                info.size = len(data)
                info.mode = 0o755
                t.addfile(info, io.BytesIO(data))
        bad = buf.getvalue()
        with self.assertRaises(deps.DepsError):
            deps.install_ffmpeg(_offer(bad), opener=_opener(bad))
        self.assertEqual(deps.resolve_ffmpeg()["version"], "7.1")

    def test_path_traversal_members_ignored(self):
        payload = _ffmpeg_tar("7.1", extra_members={
            "../evil": b"x", "/abs/evil": b"x",
            "ffmpeg-N/bin/../../evil2": b"x"})
        r = deps.install_ffmpeg(_offer(payload), opener=_opener(payload))
        self.assertEqual(r["version"], "7.1")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "evil")))
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp.name, "ffmpeg", "evil2")))

    def test_non_https_refused(self):
        offer = _offer(_ffmpeg_tar())
        offer["url"] = "http://example.invalid/ffmpeg.tar.xz"
        with self.assertRaises(deps.DepsError):
            deps.install_ffmpeg(offer, opener=_opener(b""))


class TestYtDlp(DepsTestCase):
    def _wheel(self, version="2099.1.1"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("yt_dlp/__init__.py", "")
            z.writestr("yt_dlp/version.py",
                       "__version__ = %r\n" % version)
            # yt_dlp.version.__version__ access pattern used by the probe
            z.writestr("yt_dlp/__main__.py", "")
        # make `import yt_dlp; yt_dlp.version.__version__` work
        buf2 = io.BytesIO()
        with zipfile.ZipFile(buf2, "w") as z:
            z.writestr("yt_dlp/__init__.py",
                       "from . import version\n")
            z.writestr("yt_dlp/version.py",
                       "__version__ = %r\n" % version)
        return buf2.getvalue()

    def test_install_yt_dlp_wheel_verified_and_recorded(self):
        payload = self._wheel()
        info = {"version": "2099.1.1",
                "url": "https://example.invalid/yt_dlp.whl",
                "size": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "file": "yt_dlp.whl", "source": "test"}
        rec = deps.install_yt_dlp(info, opener=_opener(payload))
        self.assertEqual(rec["version"], "2099.1.1")
        self.assertTrue(os.path.isdir(os.path.join(rec["path"], "yt_dlp")))
        self.assertEqual(deps.external_yt_dlp()["version"], "2099.1.1")

    def test_yt_dlp_checksum_mismatch(self):
        payload = self._wheel()
        info = {"version": "2099.1.1",
                "url": "https://example.invalid/yt_dlp.whl",
                "size": len(payload), "sha256": "f" * 64,
                "file": "yt_dlp.whl", "source": "test"}
        with self.assertRaises(deps.DepsError):
            deps.install_yt_dlp(info, opener=_opener(payload))
        self.assertIsNone(deps.external_yt_dlp())


class TestUpdates(DepsTestCase):
    def test_no_auto_update_without_consent_or_when_disabled(self):
        self.assertIsNone(deps.maybe_auto_update_async())
        deps._update_state(consent=True, auto_update=False, last_check=0)
        self.assertIsNone(deps.maybe_auto_update_async())
        deps._update_state(auto_update=True, last_check=10**10)
        self.assertIsNone(deps.maybe_auto_update_async())  # checked recently

    def test_update_available_and_applied(self):
        payload = _ffmpeg_tar("7.1")
        deps.install_ffmpeg(_offer(payload, tag="old"),
                            opener=_opener(payload))
        new_payload = _ffmpeg_tar("7.2")
        latest = _offer(new_payload, tag="new")
        latest["url"] = "https://example.invalid/new.tar.xz"
        with mock.patch.object(deps, "ffmpeg_latest", return_value=latest), \
             mock.patch.object(deps, "yt_dlp_latest",
                               side_effect=deps.DepsError("offline")):
            checks = deps.check_updates()
            self.assertTrue(checks["ffmpeg"]["update_available"])
            # busy (a download is running): update must defer
            r = deps.update_all(busy=lambda: True)
            self.assertEqual(r.get("skipped"), "busy")
            self.assertEqual(deps.resolve_ffmpeg()["version"], "7.1")
            r = deps.update_all(opener=_opener(new_payload))
        self.assertEqual(deps.resolve_ffmpeg()["version"], "7.2")
        # previous copy kept for rollback
        self.assertTrue(os.path.isdir(
            os.path.join(self.tmp.name, "ffmpeg", "previous")))

    def test_no_update_when_current(self):
        payload = _ffmpeg_tar("7.1")
        deps.install_ffmpeg(_offer(payload, tag="same"),
                            opener=_opener(payload))
        with mock.patch.object(deps, "ffmpeg_latest",
                               return_value=_offer(payload, tag="same")), \
             mock.patch.object(deps, "yt_dlp_latest",
                               side_effect=deps.DepsError("offline")):
            checks = deps.check_updates()
        self.assertFalse(checks["ffmpeg"]["update_available"])


class TestFallback(DepsTestCase):
    """Without ffmpeg: pre-merged video / original audio, never abort."""

    def _opts(self, mode, afmt="mp3", quality="best"):
        mgr = core.Manager.__new__(core.Manager)
        job = core.Job("https://youtube.com/watch?v=jNQXAC9IVRw", "t",
                       mode, quality, afmt, "192", self.tmp.name)
        return mgr._opts(job), job

    def test_video_fallback_is_premerged_with_warning(self):
        with mock.patch.object(core, "HAS_FFMPEG", False), \
             mock.patch.object(core, "refresh_ffmpeg", return_value=False):
            opts, job = self._opts("video")
        self.assertNotIn("+ba", opts["format"])  # no merge requested
        self.assertIn("ffmpeg is not installed", job.warning)
        self.assertNotIn("merge_output_format", opts)

    def test_audio_fallback_keeps_original_with_warning(self):
        with mock.patch.object(core, "HAS_FFMPEG", False), \
             mock.patch.object(core, "refresh_ffmpeg", return_value=False):
            opts, job = self._opts("audio", afmt="mp3")
        keys = [p["key"] for p in opts["postprocessors"]]
        self.assertNotIn("FFmpegExtractAudio", keys)
        self.assertIn("original audio", job.warning)

    def test_with_ffmpeg_merges_and_no_warning(self):
        if not core.HAS_FFMPEG:
            self.skipTest("no runnable ffmpeg on this machine")
        opts, job = self._opts("video")
        self.assertIn("+ba", opts["format"])
        self.assertEqual(job.warning, "")


if __name__ == "__main__":
    unittest.main()
