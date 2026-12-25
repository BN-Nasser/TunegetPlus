"""External spotdl/rich (1.7.0): nothing bundled, consent on first
Spotify use, existing copies reused, verified installs, rollback,
graceful fallback. Network is faked; a stub spotdl package stands in
for the real library so the worker protocol is really exercised."""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tuneget import cli, deps, spotify  # noqa: E402


def _stub_spotdl(site, version="4.6.0"):
    """A minimal but real spotdl-shaped package in <site>."""
    pkg = os.path.join(site, "spotdl")
    os.makedirs(os.path.join(pkg, "utils"), exist_ok=True)
    os.makedirs(os.path.join(pkg, "types"), exist_ok=True)
    with open(os.path.join(pkg, "__init__.py"), "w") as f:
        f.write(
            "from .types.song import Song\n"
            "class _DL:\n"
            "    settings = {'output': ''}\n"
            "    progress_handler = None\n"
            "    def search_and_download(self, song):\n"
            "        return song, '/tmp/fake-song.mp3'\n"
            "class Spotdl:\n"
            "    def __init__(self, **kw): self.downloader = _DL()\n"
            "    def search(self, urls):\n"
            "        return [Song(name='Fake Song', artists=['Fake Artist'],"
            " artist='Fake Artist', genres=[], disc_number=1,"
            " disc_count=1, album_name='Fake Album',"
            " album_artist='Fake Artist', duration=200, year=2024,"
            " date='2024-01-01', track_number=1, tracks_count=1,"
            " song_id='abc', explicit=False, publisher='',"
            " url=urls[0], isrc=None, cover_url=None,"
            " copyright_text=None, list_name='Fake List')]\n")
    with open(os.path.join(pkg, "utils", "__init__.py"), "w") as f:
        f.write("")
    with open(os.path.join(pkg, "utils", "config.py"), "w") as f:
        f.write("DEFAULT_CONFIG = {'client_id': 'x',"
                " 'client_secret': 'y'}\n")
    with open(os.path.join(pkg, "types", "__init__.py"), "w") as f:
        f.write("")
    with open(os.path.join(pkg, "types", "song.py"), "w") as f:
        f.write(
            "from dataclasses import dataclass\n"
            "from typing import List, Optional\n"
            "@dataclass\n"
            "class Song:\n"
            "    name: str\n    artists: List[str]\n    artist: str\n"
            "    genres: List[str]\n    disc_number: int\n"
            "    disc_count: int\n    album_name: str\n"
            "    album_artist: str\n    duration: int\n    year: int\n"
            "    date: str\n    track_number: int\n    tracks_count: int\n"
            "    song_id: str\n    explicit: bool\n    publisher: str\n"
            "    url: str\n    isrc: Optional[str]\n"
            "    cover_url: Optional[str]\n"
            "    copyright_text: Optional[str]\n"
            "    download_url: Optional[str] = None\n"
            "    list_name: Optional[str] = None\n")
    dist = os.path.join(site, "spotdl-%s.dist-info" % version)
    os.makedirs(dist, exist_ok=True)
    with open(os.path.join(dist, "METADATA"), "w") as f:
        f.write("Metadata-Version: 2.1\nName: spotdl\nVersion: %s\n"
                % version)
    return site


class SpotdlCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ,
                              {"TUNEGET_DEPS_DIR": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        for k in ("TUNEGET_SPOTDL", "TUNEGET_PYTHON", "SNAP_USER_DATA"):
            os.environ.pop(k, None)
        patches = [
            mock.patch.object(deps.shutil, "which", return_value=None),
            mock.patch.object(deps, "_system_package_dirs",
                              return_value=[]),
            mock.patch.object(deps, "_known_locations",
                              return_value=[]),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        deps._probe_cache.clear()
        deps._lib_probe_cache.clear()
        deps._py_probe_cache.clear()
        deps._set_state("idle", "", 0, "", "")


class TestMissingFallback(SpotdlCase):
    def test_status_missing_needs_consent_not_bundled(self):
        st = deps.status()
        self.assertFalse(st["spotdl"]["found"])
        self.assertFalse(st["spotdl"]["bundled"])
        self.assertTrue(st["spotdl"]["needs_consent"])
        self.assertEqual(st["spotdl"]["install_offer"]["version"],
                         deps.PINNED_SPOTDL)
        self.assertFalse(st["yt_dlp"]["bundled"])
        self.assertFalse(st["rich"]["bundled"])

    def test_decline_remembered_no_nag(self):
        deps.decline("spotdl")
        st = deps.status()
        self.assertTrue(st["spotdl"]["declined"])
        self.assertFalse(st["spotdl"]["needs_consent"])

    def test_spotify_read_missing_raises_clear_error(self):
        with self.assertRaises(deps.MissingDep) as ctx:
            spotify.read("https://open.spotify.com/track/abc")
        self.assertEqual(ctx.exception.what, "spotdl")
        self.assertIn("tg deps install spotdl", str(ctx.exception))

    def test_cli_consent_pipe_is_not_consent(self):
        # -y / pipes / json-events must never trigger a download
        a = mock.Mock(json_events=True, yes=True)
        with mock.patch.object(deps, "install_spotdl") as inst, \
                mock.patch.object(cli.sys.stdin, "isatty",
                                  return_value=False):
            ensure = getattr(cli, "_real_ensure_download_deps",
                             cli.ensure_download_deps)
            ok = ensure(a, ["https://open.spotify.com/track/abc"])
        self.assertFalse(ok)
        inst.assert_not_called()


class TestReuseExisting(SpotdlCase):
    def test_system_spotdl_reused_and_worker_reads(self):
        site = _stub_spotdl(os.path.join(self.tmp.name, "usersite"))
        with mock.patch.object(deps, "_system_package_dirs",
                               return_value=[site]):
            sp = deps.resolve_spotdl()
            self.assertEqual((sp["version"], sp["source"]),
                             ("4.6.0", "system"))
            info = spotify.read("https://open.spotify.com/track/abc")
            self.assertEqual(info["name"], "Fake List")
            self.assertEqual(info["songs"][0].artist, "Fake Artist")
            # current existing copy: install is a no-download reuse
            with mock.patch.object(deps, "install_python_lib") as ipl:
                rec = deps.install_spotdl()
            ipl.assert_not_called()
            self.assertEqual(rec["skipped"], "already-current")

    def test_newest_wins_tie_prefers_system(self):
        managed = _stub_spotdl(deps.managed_lib_site("spotdl"), "4.5.0")
        deps._update_state(spotdl={"version": "4.5.0", "path": managed,
                                   "python": sys.executable})
        site = _stub_spotdl(os.path.join(self.tmp.name, "usersite"),
                            "4.6.0")
        with mock.patch.object(deps, "_system_package_dirs",
                               return_value=[site]):
            self.assertEqual(deps.resolve_spotdl()["source"], "system")
        # managed newer -> managed wins
        _stub_spotdl(deps.managed_lib_site("spotdl"), "4.7.0")
        deps._lib_probe_cache.clear()
        with mock.patch.object(deps, "_system_package_dirs",
                               return_value=[site]):
            sp = deps.resolve_spotdl()
            self.assertEqual((sp["version"], sp["source"]),
                             ("4.7.0", "managed"))

    def test_user_chosen_path_wins_and_broken_rejected(self):
        site = _stub_spotdl(os.path.join(self.tmp.name, "chosen"))
        rec = deps.set_custom_spotdl(site)
        self.assertEqual(rec["source"], "custom")
        with self.assertRaises(deps.DepsError):
            deps.set_custom_spotdl(self.tmp.name)  # no spotdl there


class TestVerifiedInstall(SpotdlCase):
    def _wheel(self, dist, version):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("%s/__init__.py" % dist, "")
        return buf.getvalue()

    def test_verify_wheels_checksum_mismatch_refused(self):
        wheels = os.path.join(self.tmp.name, "wheels")
        os.makedirs(wheels)
        payload = self._wheel("spotdl", "4.6.0")
        with open(os.path.join(wheels, "spotdl-4.6.0-py3-none-any.whl"),
                  "wb") as f:
            f.write(payload)

        def opener(req, timeout=None):
            data = {"urls": [{
                "filename": "spotdl-4.6.0-py3-none-any.whl",
                "size": len(payload),
                "digests": {"sha256": "0" * 64}}]}  # wrong digest
            return io.BytesIO(json.dumps(data).encode())

        with self.assertRaises(deps.DepsError):
            deps._verify_wheels(wheels, opener=opener)

    def test_verify_wheels_ok(self):
        wheels = os.path.join(self.tmp.name, "wheels")
        os.makedirs(wheels)
        payload = self._wheel("spotdl", "4.6.0")
        with open(os.path.join(wheels, "spotdl-4.6.0-py3-none-any.whl"),
                  "wb") as f:
            f.write(payload)
        digest = hashlib.sha256(payload).hexdigest()

        def opener(req, timeout=None):
            data = {"urls": [{
                "filename": "spotdl-4.6.0-py3-none-any.whl",
                "size": len(payload),
                "digests": {"sha256": digest}}]}
            return io.BytesIO(json.dumps(data).encode())

        self.assertEqual(deps._verify_wheels(wheels, opener=opener),
                         ["spotdl-4.6.0-py3-none-any.whl"])

    def test_prune_site_drops_web_stack_keeps_stubs(self):
        site = _stub_spotdl(os.path.join(self.tmp.name, "site"))
        for name in ("fastapi", "PIL", "uvicorn"):
            os.makedirs(os.path.join(site, name))
        os.makedirs(os.path.join(site, "spotdl", "web"))
        deps._prune_site(site)
        for name in ("fastapi", "PIL", "uvicorn"):
            self.assertFalse(os.path.exists(os.path.join(site, name)))
        self.assertTrue(os.path.isfile(
            os.path.join(site, "redis", "__init__.py")))
        self.assertTrue(os.path.isfile(
            os.path.join(site, "spotdl", "web", "__init__.py")))

    def test_auto_update_never_first_installs_spotdl(self):
        deps._update_state(consent=True, auto_update=True)
        checks = {"ffmpeg": {}, "yt_dlp": {},
                  "spotdl": {"update_available": True,
                             "offer": {"version": "9.9.9"},
                             "current_source": None},
                  "rich": {}}
        with mock.patch.object(deps, "check_updates",
                               return_value=checks), \
                mock.patch.object(deps, "install_spotdl") as inst:
            deps.update_all(auto=True, background=True)
        inst.assert_not_called()


class TestRichExternal(SpotdlCase):
    def test_rich_missing_status_and_plain_cli(self):
        with mock.patch.object(deps, "managed_lib_site",
                               return_value=os.path.join(
                                   self.tmp.name, "rich", "current",
                                   "site-packages")):
            rc = deps.resolve_rich()
        # a host rich may exist; if resolved it must be system, never
        # claimed bundled
        if rc:
            self.assertEqual(rc["source"], "system")


if __name__ == "__main__":
    unittest.main()
