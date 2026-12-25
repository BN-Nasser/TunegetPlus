"""External dependency manager (deps.py): consent, verified user-level
install, atomic swap + rollback, auto-update, and the no-ffmpeg fallback.

All network access is faked with an opener; archives are built locally.
"""
import hashlib
import io
import json
import os
import pathlib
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
        # isolate from any system yt-dlp package on the host
        dirs = mock.patch.object(deps, "_system_yt_dlp_package_dirs",
                                 return_value=[])
        dirs.start()
        self.addCleanup(dirs.stop)
        # isolate from the host's real ffmpeg (a newer system copy
        # would correctly win resolution over the fake managed ones)
        for target, kw in ((deps, {"_known_locations":
                                   mock.Mock(return_value=[])}),):
            m = mock.patch.multiple(target, **kw)
            m.start()
            self.addCleanup(m.stop)
        w = mock.patch.object(deps.shutil, "which", return_value=None)
        w.start()
        self.addCleanup(w.stop)
        for k in ("TUNEGET_SPOTDL", "TUNEGET_PYTHON"):
            os.environ.pop(k, None)
        # isolate from host spotdl/rich; rich install is stubbed so
        # install_all never shells out to pip in unit tests
        for target, kw in (
                (deps, {"system_spotdl": mock.Mock(return_value=None),
                        "install_rich": mock.Mock(
                            return_value={"version": deps.PINNED_RICH,
                                          "skipped": "test"})}),):
            m = mock.patch.multiple(target, **kw)
            m.start()
            self.addCleanup(m.stop)
        # a pre-existing managed yt-dlp (old) so needs_consent reflects
        # ffmpeg only, as these tests intend; yt-dlp-specific tests
        # override as needed
        yd = os.path.join(self.tmp.name, "python", "yt-dlp-2020.1.1",
                          "yt_dlp")
        os.makedirs(yd)
        deps.save_state({"yt_dlp": {
            "version": "2020.1.1",
            "path": os.path.join(self.tmp.name, "python",
                                 "yt-dlp-2020.1.1")}})
        deps._probe_cache.clear()
        deps._lib_probe_cache.clear()
        deps._py_probe_cache.clear()
        deps._set_state("idle", "", 0, "", "")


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
        # 1.7.3: ffmpeg ONLY -- ffprobe is optional and extracting it
        # would double the installed size for no feature
        self.assertIsNone(r["ffprobe"])
        self.assertFalse(os.path.exists(
            os.path.join(os.path.dirname(r["path"]), "ffprobe")))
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
        # the pre-existing copy is untouched
        self.assertEqual(deps.external_yt_dlp()["version"], "2020.1.1")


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
            # busy (a download is running): the update downloads and
            # stages in the background but must NOT swap mid-download
            r = deps.update_all(busy=lambda: True,
                                opener=_opener(new_payload))
            self.assertEqual(deps.resolve_ffmpeg()["version"], "7.1")
            self.assertIsNotNone(deps.pending_ffmpeg())
            self.assertEqual(deps.STATE["state"], "ready")
            # idle now: the staged copy activates, no re-download
            self.assertTrue(deps.apply_pending_ffmpeg(
                busy=lambda: False))
            self.assertEqual(deps.resolve_ffmpeg()["version"], "7.2")
            r = deps.update_all(opener=_opener(new_payload))
        self.assertEqual(deps.resolve_ffmpeg()["version"], "7.2")
        # previous copy kept for rollback
        self.assertTrue(os.path.isdir(
            os.path.join(self.tmp.name, "ffmpeg", "previous")))

    def test_no_redownload_when_managed_digest_matches_latest(self):
        # Rolling "latest" release: same archive digest = same build.
        payload = _ffmpeg_tar("7.1")
        deps.install_ffmpeg(_offer(payload, tag="autobuild-old"),
                            opener=_opener(payload))
        latest = _offer(payload, tag="latest")
        latest["file"] = "ffmpeg-master-latest-linux64-gpl.tar.xz"
        with mock.patch.object(deps, "ffmpeg_latest",
                               return_value=latest), \
             mock.patch.object(deps, "yt_dlp_latest",
                               side_effect=deps.DepsError("offline")):
            checks = deps.check_updates()
            self.assertFalse(checks["ffmpeg"]["update_available"])
            r = deps.update_all(opener=lambda req, timeout=None:
                                (_ for _ in ()).throw(
                                    AssertionError("downloaded")))
            self.assertNotIn("ffmpeg", r["updated"])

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


class TestReuseExisting(DepsTestCase):
    """Mohamed's rule: an existing dependency is reused, never
    downloaded again; only a genuinely old copy is updated, and only
    with consent / auto-update."""

    def _system_ffmpeg(self, version="7.1", ffprobe=True):
        bindir = os.path.join(self.tmp.name, "sysbin-" + version)
        os.makedirs(bindir, exist_ok=True)
        for name in (("ffmpeg", "ffprobe") if ffprobe else ("ffmpeg",)):
            path = os.path.join(bindir, name)
            with open(path, "wb") as f:
                f.write(_fake_bin(name, version))
            os.chmod(path, 0o755)
        return bindir

    def _patch_system(self, bindir):
        return mock.patch.multiple(
            deps, _known_locations=mock.Mock(return_value=[])), \
            mock.patch.object(
                deps.shutil, "which",
                side_effect=lambda n: os.path.join(bindir, n)
                if os.path.exists(os.path.join(bindir, n)) else None)

    def _no_download(self):
        def boom(req, timeout=None):
            raise AssertionError("download attempted")
        return boom

    def test_existing_current_ffmpeg_no_download_no_prompt(self):
        bindir = self._system_ffmpeg("7.1")
        a, b = self._patch_system(bindir)
        with a, b:
            st = deps.status()
            self.assertTrue(st["ffmpeg"]["found"])
            self.assertEqual(st["ffmpeg"]["source"], "system")
            self.assertFalse(st["needs_consent"])  # no prompt
            self.assertIsNone(st["ffmpeg"]["install_offer"])
            with mock.patch.object(deps, "yt_dlp_latest",
                                   side_effect=deps.DepsError("offline")):
                r = deps.install_all(opener=self._no_download())
            self.assertEqual(r["ffmpeg"]["version"], "7.1")

    def test_existing_newer_than_managed_wins(self):
        payload = _ffmpeg_tar("7.1")
        deps.install_ffmpeg(_offer(payload), opener=_opener(payload))
        bindir = self._system_ffmpeg("8.0")
        a, b = self._patch_system(bindir)
        with a, b:
            r = deps.resolve_ffmpeg()
        self.assertEqual((r["source"], r["version"]), ("system", "8.0"))

    def test_managed_newer_than_system_wins(self):
        payload = _ffmpeg_tar("8.0")
        deps.install_ffmpeg(_offer(payload), opener=_opener(payload))
        bindir = self._system_ffmpeg("7.1")
        a, b = self._patch_system(bindir)
        with a, b:
            r = deps.resolve_ffmpeg()
        self.assertEqual((r["source"], r["version"]), ("managed", "8.0"))

    def test_existing_older_no_consent_no_download(self):
        bindir = self._system_ffmpeg("5.1")
        a, b = self._patch_system(bindir)
        latest = _offer(_ffmpeg_tar("7.2"), tag="new")
        with a, b, mock.patch.object(deps, "ffmpeg_latest",
                                     return_value=latest), \
             mock.patch.object(deps, "yt_dlp_latest",
                               side_effect=deps.DepsError("offline")):
            checks = deps.check_updates()
            self.assertTrue(checks["ffmpeg"]["update_available"])
            # auto-update without consent: nothing happens
            r = deps.update_all(auto=True, opener=self._no_download())
            self.assertEqual(r.get("skipped"),
                             "no-consent-or-auto-update-off")
            self.assertEqual(deps.resolve_ffmpeg()["version"], "5.1")
            self.assertIsNone(deps.maybe_auto_update_async())

    def test_existing_older_with_consent_updates_once(self):
        bindir = self._system_ffmpeg("5.1")
        a, b = self._patch_system(bindir)
        new_payload = _ffmpeg_tar("7.2")
        latest = _offer(new_payload, tag="new")
        deps._update_state(consent=True, auto_update=True, last_check=0)
        with a, b, mock.patch.object(deps, "ffmpeg_latest",
                                     return_value=latest), \
             mock.patch.object(deps, "yt_dlp_latest",
                               side_effect=deps.DepsError("offline")):
            r = deps.update_all(auto=True, opener=_opener(new_payload))
            self.assertIn("ffmpeg", r["updated"])
            self.assertEqual(deps.resolve_ffmpeg()["version"], "7.2")
            # second run: current now, no download at all
            r = deps.update_all(auto=True, opener=self._no_download())
            self.assertNotIn("ffmpeg", r["updated"])

    def test_unparseable_version_working_copy_is_used(self):
        bindir = os.path.join(self.tmp.name, "weirdbin")
        os.makedirs(bindir)
        for name in ("ffmpeg", "ffprobe"):
            path = os.path.join(bindir, name)
            with open(path, "w") as f:
                f.write("#!/bin/sh\necho '%s custom-build ready'\n"
                        % name)
            os.chmod(path, 0o755)
        a, b = self._patch_system(bindir)
        with a, b:
            st = deps.status()
            self.assertTrue(st["ffmpeg"]["found"])
            self.assertEqual(st["ffmpeg"]["version"], "unknown")
            self.assertFalse(st["needs_consent"])
            self.assertFalse(deps.ffmpeg_update_needed("unknown"))
            with mock.patch.object(deps, "yt_dlp_latest",
                                   side_effect=deps.DepsError("offline")):
                deps.install_all(opener=self._no_download())

    def test_ffmpeg_without_ffprobe_needs_no_download(self):
        # 1.7.3: ffprobe is optional -- a current ffmpeg without it
        # prompts for nothing and downloads nothing.
        bindir = self._system_ffmpeg("7.1", ffprobe=False)
        a, b = self._patch_system(bindir)
        with a, b:
            st = deps.status()
            self.assertTrue(st["ffmpeg"]["found"])
            self.assertTrue(st["ffmpeg"]["ffprobe_missing"])
            self.assertTrue(st["ffmpeg"]["ffprobe_optional"])
            self.assertFalse(st["needs_consent"])
            self.assertIsNone(st["ffmpeg"]["install_offer"])
            with mock.patch.object(deps, "yt_dlp_latest",
                                   side_effect=deps.DepsError("offline")):
                deps.install_all(opener=self._no_download())
            # explicit on-demand ffprobe still works and pairs up
            payload = _ffmpeg_tar("7.1")
            r = deps.install_ffprobe(_offer(payload),
                                     opener=_opener(payload))
            self.assertIn("current", r["path"])
            self.assertTrue(deps.resolve_ffmpeg()["ffprobe"])
            # and removing the managed copy frees it again, system
            # ffmpeg untouched
            freed = deps.remove_managed_ffprobe()
            self.assertGreater(freed, 0)
            self.assertIsNone(deps.resolve_ffmpeg()["ffprobe"])
            self.assertEqual(deps.resolve_ffmpeg()["version"], "7.1")

    def test_existing_ffprobe_is_paired_not_duplicated(self):
        bindir = self._system_ffmpeg("7.1", ffprobe=True)
        a, b = self._patch_system(bindir)
        with a, b:
            r = deps.install_ffprobe(opener=self._no_download())
            self.assertEqual(r["skipped"], "already-present")
            self.assertTrue(r["path"].startswith(bindir))

    def test_ui_ffprobe_optional_and_snap_honesty(self):
        html = (pathlib.Path(__file__).parent.parent / "tuneget" /
                "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("ffprobe (optional)", html)
        self.assertIn("remove-ffprobe", html)
        self.assertIn("Why not reuse your system ffmpeg?", html)
        self.assertIn("Outside Snap, existing copies are reused", html)
        self.assertNotIn("managed pair", html)

    def test_pinned_installed_size_is_ffmpeg_only(self):
        # measured from the pinned archives 2026-12-25 (SHA verified):
        # linux-x64 ffmpeg 180,711,152 B, old pair 361,180,576 B
        pin = deps.PINNED_FFMPEG["linux-x64"]
        self.assertEqual(pin["installed_size"], 180711152)
        pair = pin["installed_size"] + pin["ffprobe_size"]
        self.assertLess(pin["installed_size"], pair * 0.51)
        offer = deps.ffmpeg_install_offer()
        if offer and offer["platform"] == "linux-x64":
            self.assertFalse(offer["includes_ffprobe"])

    def test_yt_dlp_current_existing_no_download(self):
        info = {"version": "2020.1.1",
                "url": "https://example.invalid/yt_dlp.whl",
                "size": 10, "sha256": "0" * 64,
                "file": "yt_dlp.whl", "source": "test"}
        with mock.patch.object(deps, "_bundled_yt_dlp_version",
                               return_value="2020.1.1"), \
             mock.patch.object(deps.shutil, "which", return_value=None):
            rec = deps.install_yt_dlp(info, opener=self._no_download())
        self.assertEqual(rec["skipped"], "already-current")

    def test_yt_dlp_system_package_reused_and_activated(self):
        root = os.path.join(self.tmp.name, "site-packages")
        os.makedirs(os.path.join(root, "yt_dlp"))
        with open(os.path.join(root, "yt_dlp", "version.py"), "w") as f:
            f.write("__version__ = '2099.5.5'\n")
        with mock.patch.object(deps, "_system_yt_dlp_package_dirs",
                               return_value=[root]), \
             mock.patch.object(deps.shutil, "which", return_value=None), \
             mock.patch.object(deps, "_bundled_yt_dlp_version",
                               return_value="2020.1.1"):
            eff = deps.effective_yt_dlp()
            self.assertEqual((eff["version"], eff["source"]),
                             ("2099.5.5", "system"))
            path = deps.activate_external_yt_dlp()
            try:
                self.assertEqual(path, root)
                self.assertEqual(deps.ACTIVE_YT_DLP_SOURCE, "system")
            finally:
                if root in sys.path:
                    sys.path.remove(root)
            # and a download of the same version is refused as duplicate
            info = {"version": "2099.5.5",
                    "url": "https://example.invalid/yt_dlp.whl",
                    "size": 10, "sha256": "0" * 64,
                    "file": "yt_dlp.whl", "source": "test"}
            rec = deps.install_yt_dlp(info, opener=self._no_download())
            self.assertEqual(rec["skipped"], "already-current")


class TestBackgroundUpdate(DepsTestCase):
    """Premium background updates: never block, never swap mid-use,
    failure leaves the working copy alone, status reflects progress."""

    def test_background_failure_keeps_working_copy(self):
        payload = _ffmpeg_tar("7.1")
        deps.install_ffmpeg(_offer(payload, tag="old"),
                            opener=_opener(payload))
        latest = _offer(_ffmpeg_tar("7.2"), tag="new")

        def boom(req, timeout=None):
            raise OSError("network down")
        with mock.patch.object(deps, "ffmpeg_latest",
                               return_value=latest), \
             mock.patch.object(deps, "yt_dlp_latest",
                               side_effect=deps.DepsError("offline")):
            r = deps.update_all(opener=boom, background=True)
        self.assertIn("ffmpeg", r["errors"])
        self.assertEqual(deps.resolve_ffmpeg()["version"], "7.1")
        self.assertEqual(deps.STATE["state"], "error")
        self.assertTrue(deps.status()["ffmpeg"]["found"])

    def test_status_reflects_checking_and_ready(self):
        payload = _ffmpeg_tar("7.1")
        deps.install_ffmpeg(_offer(payload, tag="old"),
                            opener=_opener(payload))
        new_payload = _ffmpeg_tar("7.2")
        latest = _offer(new_payload, tag="new")
        seen = []
        orig = deps._set_state

        def spy(state, *a, **kw):
            seen.append(state)
            return orig(state, *a, **kw)
        with mock.patch.object(deps, "_set_state", spy), \
             mock.patch.object(deps, "ffmpeg_latest",
                               return_value=latest), \
             mock.patch.object(deps, "yt_dlp_latest",
                               side_effect=deps.DepsError("offline")):
            deps.update_all(busy=lambda: True,
                            opener=_opener(new_payload), background=True)
        self.assertIn("checking", seen)
        self.assertIn("downloading", seen)
        st = deps.status()
        self.assertEqual(st["install_state"]["state"], "ready")
        self.assertEqual(st["ffmpeg"]["pending_version"], "7.2")
        self.assertEqual(st["ffmpeg"]["version"], "7.1")  # still in use

    def test_auto_update_thread_does_not_block_caller(self):
        import threading
        payload = _ffmpeg_tar("7.1")
        deps.install_ffmpeg(_offer(payload, tag="old"),
                            opener=_opener(payload))
        deps._update_state(consent=True, auto_update=True, last_check=0,
                           ffmpeg={"version": "7.1", "tag": "old",
                                   "installed_at": 0})
        gate = threading.Event()

        def slow_latest(opener=None):
            gate.wait(10)
            raise deps.DepsError("offline")
        with mock.patch.object(deps, "ffmpeg_latest", slow_latest), \
             mock.patch.object(deps, "yt_dlp_latest",
                               side_effect=deps.DepsError("offline")):
            t = deps.maybe_auto_update_async(busy=lambda: False)
            self.assertIsNotNone(t)
            self.assertTrue(t.is_alive())  # caller already returned
            gate.set()
            t.join(10)
        self.assertFalse(t.is_alive())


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
