"""1.7.7 desktop Spotify tab: automatic per-playlist folders under a
persisted base folder, editable names, rename while downloading."""
import os, sys, tempfile, types, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tuneget import core, server

ROOT = os.path.join(os.path.dirname(__file__), "..")
PL1 = "https://open.spotify.com/playlist/AAA111"
PL2 = "https://open.spotify.com/playlist/BBB222"
PL3 = "https://open.spotify.com/playlist/CCC333"


class FakeStore:
    def load_queue(self): return []
    def save_queue(self, specs): self.saved = specs
    def in_history(self, url, mode): return False
    def add_history(self, *a): pass


def fake_read_factory(names):
    def read(url, fmt="mp3", bitrate="192"):
        name = names[url]
        songs = [types.SimpleNamespace(artist="Artist %d" % i,
                                       name="Song %d" % i)
                 for i in (1, 2)]
        return {"name": name, "kind": "playlist", "songs": songs}
    return read


def make_mgr():
    return core.Manager(workers=0, store=FakeStore())


class TestSanitize(unittest.TestCase):
    def test_traversal_and_separators_flattened(self):
        for raw in ("../../etc/passwd", "..\\..\\Windows", "/etc/shadow",
                    "a/b/c", "C:\\Users\\x", "....//....//x"):
            out = core.sanitize_folder_name(raw)
            self.assertNotIn("/", out, raw)
            self.assertNotIn("\\", out, raw)
            self.assertNotIn(out, (".", ".."))
            joined = os.path.join("/base", out)
            self.assertEqual(os.path.commonpath(["/base", joined]), "/base")

    def test_illegal_reserved_and_empty(self):
        self.assertEqual(core.sanitize_folder_name('a:b*c?d"e<f>g|h'),
                         "a_b_c_d_e_f_g_h")
        self.assertEqual(core.sanitize_folder_name("CON"), "CON_")
        self.assertEqual(core.sanitize_folder_name("nul.txt"), "nul.txt_")
        self.assertEqual(core.sanitize_folder_name(""), "Spotify playlist")
        self.assertEqual(core.sanitize_folder_name("..."), "Spotify playlist")
        self.assertEqual(core.sanitize_folder_name("  ", fallback="Chill"),
                         "Chill")
        self.assertEqual(core.sanitize_folder_name("name...  "), "name")
        self.assertLessEqual(len(core.sanitize_folder_name("x" * 300)), 100)

    def test_dedupe_case_insensitive(self):
        self.assertEqual(
            core.dedupe_folder_names(["Chill", "chill", "CHILL", "Focus"]),
            ["Chill", "chill (2)", "CHILL (3)", "Focus"])


class TestBaseFolderPersistence(unittest.TestCase):
    def test_saved_base_folder_survives_restart(self):
        with tempfile.TemporaryDirectory() as td:
            settings = os.path.join(td, "settings.json")
            base = os.path.join(td, "My Music")
            old = dict(core.SETTINGS)
            try:
                with mock.patch.object(core, "_settings_path",
                                       return_value=settings):
                    core.SETTINGS["spotify_outdir"] = None
                    self.assertEqual(core.set_spotify_base_dir(base), base)
                    self.assertTrue(os.path.isdir(base))
                    # Simulate a restart: forget in-memory state, reload.
                    core.SETTINGS["spotify_outdir"] = None
                    core.load_settings()
                    self.assertEqual(core.get_spotify_base_dir(), base)
                    with self.assertRaises(ValueError):
                        core.set_spotify_base_dir("  ")
            finally:
                core.SETTINGS.clear()
                core.SETTINGS.update(old)


class TestMultiplePlaylists(unittest.TestCase):
    def test_distinct_editable_folders_and_duplicates(self):
        names = {PL1: "Chill", PL2: "Chill", PL3: "Deep Focus"}
        mgr = make_mgr()
        with tempfile.TemporaryDirectory() as base, \
                mock.patch.object(core.spotify, "read",
                                  fake_read_factory(names)):
            r = mgr.add([], mode="audio", outdir=base, spotify_items=[
                {"url": PL1, "folder": "Morning Chill"},   # edited name
                {"url": PL2},                              # automatic
                {"url": PL3, "folder": "Morning Chill"},   # duplicate edit
            ])
            self.assertEqual(r["errors"], [])
            self.assertEqual(len(r["added"]), 6)
            folders = [p["folder"] for p in r["playlists"]]
            self.assertEqual(folders, ["Morning Chill", "Chill",
                                       "Morning Chill (2)"])
            for p in r["playlists"]:
                self.assertEqual(os.path.dirname(p["outdir"]), base)
                self.assertEqual(p["tracks"], 2)
            groups = {j.group for j in mgr.jobs}
            self.assertEqual(groups, {"Spotify: Morning Chill",
                                      "Spotify: Chill",
                                      "Spotify: Morning Chill (2)"})
            # Every job of a playlist shares that playlist's folder.
            for j in mgr.jobs:
                self.assertEqual(j.group, "Spotify: " +
                                 os.path.basename(j.outdir))

    def test_folder_name_per_url_and_traversal_edit(self):
        mgr = make_mgr()
        with tempfile.TemporaryDirectory() as base, \
                mock.patch.object(core.spotify, "read",
                                  fake_read_factory({PL1: "Chill"})):
            r = mgr.add([PL1], mode="audio", outdir=base,
                        folder_name="../../evil")
            self.assertEqual(r["errors"], [])
            outdir = mgr.jobs[0].outdir
            self.assertEqual(os.path.dirname(outdir), base)
            self.assertNotIn("..", os.path.basename(outdir).split("_")[0]
                             .replace(".", "") or "x")
            self.assertEqual(os.path.commonpath([base, outdir]), base)


class TestRenameWhileDownloading(unittest.TestCase):
    def _group(self, mgr, base, folder="Old Name"):
        outdir = os.path.join(base, folder)
        os.makedirs(outdir)
        done_file = os.path.join(outdir, "Artist - Done.mp3")
        with open(done_file, "wb") as f:
            f.write(b"audio")
        jobs = []
        for title, state in (("done track", "done"),
                             ("active track", "downloading"),
                             ("queued track", "queued")):
            j = core.Job("spotdl", title, "audio", "best", "mp3", "192",
                         outdir, group="Spotify: " + folder, opts={})
            j.state = state
            mgr.jobs.append(j)
            jobs.append(j)
        jobs[0].file = done_file
        return outdir, done_file, jobs

    def test_pending_then_applied_between_tracks(self):
        mgr = make_mgr()
        with tempfile.TemporaryDirectory() as base:
            outdir, done_file, jobs = self._group(mgr, base)
            r = mgr.rename_group_folder("New Name",
                                        group="Spotify: Old Name",
                                        outdir=outdir)
            # Active track is being written: rename waits, nothing moves.
            self.assertTrue(r["pending"])
            self.assertTrue(os.path.isfile(done_file))
            self.assertEqual(jobs[2].opts["pending_folder"], "New Name")
            self.assertEqual(jobs[2].view()["pending_folder"], "New Name")
            # The active track finishes -> rename applies before the
            # queued track starts; queued job lands in the new folder.
            mgr._maybe_apply_pending("Spotify: Old Name",
                                     exclude_id=jobs[1].id)
            new_dir = os.path.join(base, "New Name")
            self.assertFalse(os.path.exists(outdir))
            self.assertTrue(os.path.isfile(
                os.path.join(new_dir, "Artist - Done.mp3")))
            for j in jobs:
                self.assertEqual(j.outdir, new_dir)
                self.assertEqual(j.group, "Spotify: New Name")
                self.assertNotIn("pending_folder", j.opts)
            self.assertEqual(jobs[0].file,
                             os.path.join(new_dir, "Artist - Done.mp3"))

    def test_immediate_rename_collision_and_traversal(self):
        mgr = make_mgr()
        with tempfile.TemporaryDirectory() as base:
            outdir, done_file, jobs = self._group(mgr, base)
            for j in jobs:
                j.state = "done"
            taken = os.path.join(base, "Taken")
            os.makedirs(taken)
            with open(os.path.join(taken, "keep.mp3"), "wb") as f:
                f.write(b"keep")
            r = mgr.rename_group_folder("Taken", outdir=outdir)
            self.assertFalse(r["pending"])
            self.assertEqual(r["folder"], "Taken (2)")  # never merges
            self.assertTrue(os.path.isfile(os.path.join(taken, "keep.mp3")))
            self.assertTrue(os.path.isfile(
                os.path.join(base, "Taken (2)", "Artist - Done.mp3")))
            r = mgr.rename_group_folder("../../escape",
                                        outdir=os.path.join(base, "Taken (2)"))
            self.assertEqual(os.path.dirname(r["outdir"]), base)
            self.assertTrue(os.path.isdir(r["outdir"]))

    def test_unknown_group_rejected(self):
        mgr = make_mgr()
        with self.assertRaises(ValueError):
            mgr.rename_group_folder("X", group="Spotify: Nope")


class TestApiPayload(unittest.TestCase):
    def _handler(self):
        h = server.H.__new__(server.H)
        h.sent = []
        h._send = lambda code, body, ctype="application/json": \
            h.sent.append((code, body))
        return h

    def test_add_spotify_items_and_rename_and_base(self):
        calls = {}

        class FakeMgr:
            def add(self, urls, *a, **kw):
                calls["add"] = (urls, a, kw)
                return {"added": [1], "errors": [], "skipped": [],
                        "playlists": []}
            def rename_group_folder(self, name, group=None, outdir=None):
                calls["rename"] = (name, group, outdir)
                return {"ok": True, "pending": True, "folder": name}

        old_mgr = server.MGR
        server.MGR = FakeMgr()
        try:
            h = self._handler(); h.path = "/api/add"
            h._route({"urls": [PL1, PL2], "mode": "audio", "afmt": "mp3",
                      "bitrate": "320", "outdir": "/base",
                      "spotify_items": [{"url": PL1, "folder": "A"},
                                        {"url": PL2, "folder": "B"}]})
            self.assertEqual(h.sent[0][0], 200)
            kw = calls["add"][2]
            self.assertEqual(kw["spotify_items"][1]["folder"], "B")
            self.assertEqual(calls["add"][1][3], "320")

            h = self._handler(); h.path = "/api/spotify/rename-folder"
            h._route({"group": "Spotify: A", "outdir": "/base/A",
                      "folder_name": "Renamed"})
            self.assertEqual(calls["rename"],
                             ("Renamed", "Spotify: A", "/base/A"))
            self.assertTrue(h.sent[0][1]["pending"])

            with tempfile.TemporaryDirectory() as td:
                base = os.path.join(td, "base")
                with mock.patch.object(core, "set_spotify_base_dir",
                                       return_value=base) as setter:
                    h = self._handler(); h.path = "/api/spotify/base-folder"
                    h._route({"path": base})
                    setter.assert_called_once_with(base)
                    self.assertEqual(h.sent[0][1]["spotify_outdir"], base)
        finally:
            server.MGR = old_mgr


class TestUiWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "tuneget", "web", "index.html"),
                  encoding="utf-8") as f:
            cls.html = f.read()

    def test_spotify_tab_base_first_and_rename_affordance(self):
        h = self.html
        self.assertIn("['spotify','Spotify','music']", h)
        # Base folder is step 1, before the links step.
        self.assertLess(h.index("Base folder"), h.index("Playlist links"))
        self.assertIn("saved — remembered after restart", h)
        self.assertIn("/api/spotify/base-folder", h)
        self.assertIn("pick_folder", h)          # native Change… picker
        self.assertIn("Folder name — automatic, edit if you like", h)
        self.assertIn("Download all", h)
        self.assertIn("spotify_items", h)
        self.assertIn("This tab is Spotify-only", h)
        self.assertIn("Rename folder", h)        # queue group header
        self.assertIn("/api/spotify/rename-folder", h)
        self.assertIn("renames to", h)           # pending state shown
        self.assertIn("Install spotdl", h)       # consent/install state
        # Download tab no longer mixes Spotify in.
        self.assertIn("Spotify playlists have their own tab", h)

    def test_version_177(self):
        from tuneget import __version__
        self.assertEqual(__version__, "1.7.8")
        with open(os.path.join(ROOT, "pyproject.toml"),
                  encoding="utf-8") as f:
            self.assertIn('version = "1.7.8"', f.read())


if __name__ == "__main__":
    unittest.main()
