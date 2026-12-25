"""Terminal tests: parser, dispatch, plain rendering, TUI keys, JSON contract.

The engine (`core`) is stubbed, so these run anywhere without network,
yt-dlp or ffmpeg.  Real-download QA is separate (see terminal QA report).
"""
import io, json, os, sys, types, unittest
from contextlib import redirect_stdout, redirect_stderr

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# --- stub engine before cli imports it -------------------------------------
core = types.ModuleType("tuneget.core")
core.SETTINGS = {"cookies_file": None, "cookies_browser": None,
                 "embed": True, "chapters": True, "skip_known": True}
core.split_links = lambda text: [u for u in (text or "").replace(",", " ").split() if u]
core.default_dir = lambda: "/tmp/Tuneget"
core.preview = lambda urls: [
    {"url": u, "kind": "playlist", "title": "Demo Playlist", "count": 2,
     "duration": 372, "chapters": [{"start": 0, "title": "Intro"}],
     "items": [{"title": "First Song", "url": u + "/1", "duration": 200},
               {"title": "Second Song", "url": u + "/2", "duration": 172}]}
    for u in urls]
core.search_youtube = lambda q, n=10: [
    {"title": "Result One", "channel": "Chan", "duration": 213,
     "url": "https://youtu.be/aaaaaaaaaaa"}]
core.diagnostics = lambda: {"yt_dlp": "2025.1.1", "ffmpeg": True, "node": True,
                            "spotdl": "4.2.0", "nvenc": False, "vaapi": False}
core.analyze = lambda url: {"title": "T", "kind": "video", "count": 1,
                            "duration": 60, "uploader": "U", "formats": [],
                            "chapters": [], "subtitles": [], "entries": []}


class FakeStore:
    rows = []
    queue_specs = []

    def history(self, n=30):
        return list(self.rows)[:n]

    def clear_history(self):
        self.rows = []

    def load_queue(self):
        return list(self.queue_specs)

    def q(self, sql, a=(), one=False):
        for r in self.rows:
            if a and r.get("url") == a[0]:
                return r if one else [r]
        return None if one else []


class FakeManager:
    last = None

    def __init__(self, workers=3, store=None):
        self.store = store
        self.jobs = []
        FakeManager.last = self

    def add(self, urls, mode="video", quality="best", afmt="mp3",
            bitrate="192", outdir=None, **opts):
        self.call = (list(urls), mode, quality, afmt, opts)
        added, skipped = [], []
        for i, u in enumerate(urls, 1):
            if u.endswith("/dup"):
                skipped.append(u)
                continue
            job = {"id": i, "title": "Song %d" % i, "state": "done",
                   "pct": 100.0, "speed": 0, "eta": 0, "elapsed": 3,
                   "size": 2048, "error": "", "file": "/tmp/Tuneget/song.mp3",
                   "mode": mode, "quality": quality, "outdir": outdir}
            self.jobs.append(job)
            added.append(job)
        return {"added": added, "errors": [], "skipped": skipped}

    def snapshot(self):
        return list(self.jobs)

    def cancel(self, jid=None):
        pass


core.Store = FakeStore
core.Manager = FakeManager
sys.modules.setdefault("tuneget.core", core)

from tuneget import cli, term, tui  # noqa: E402
cli.core = core
# Dependency consent is tested in test_deps; here deps are present.
cli._real_ensure_download_deps = cli.ensure_download_deps
cli.ensure_download_deps = lambda a, urls: True
cli.ensure_ffmpeg_consent = lambda a: True


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class TestBareUrl(unittest.TestCase):
    def test_bare_url_downloads_with_defaults(self):
        code, out, _ = run(["https://youtu.be/aaaaaaaaaaa", "-y"])
        self.assertEqual(code, 0)
        urls, mode, quality, afmt, opts = FakeManager.last.call
        self.assertEqual((mode, quality), ("video", "best"))
        self.assertIn("1/1 downloaded", out)

    def test_bare_url_audio_mp3(self):
        code, _, _ = run(["https://open.spotify.com/track/x", "--audio", "mp3"])
        self.assertEqual(code, 0)
        _, mode, _, afmt, _ = FakeManager.last.call
        self.assertEqual((mode, afmt), ("audio", "mp3"))

    def test_bare_url_audio_bare_flag_and_video_quality(self):
        run(["https://youtu.be/aaaaaaaaaaa", "--audio"])
        self.assertEqual(FakeManager.last.call[1:4], ("audio", "best", "mp3"))
        run(["https://youtu.be/aaaaaaaaaaa", "--video", "1080"])
        self.assertEqual(FakeManager.last.call[1:3], ("video", "1080"))

    def test_preset_and_schedule_and_limit(self):
        run(["https://youtu.be/aaaaaaaaaaa", "--preset", "artist-title",
             "--at", "03:00", "--limit", "500", "--subs", "en,ar"])
        opts = FakeManager.last.call[4]
        self.assertIn("%(artist", opts["filename_template"])
        self.assertEqual(opts["ratelimit_kbps"], 500)
        self.assertEqual(opts["subs"], ["en", "ar"])
        self.assertIn("run_at", opts)

    def test_duplicate_message_shows_path(self):
        FakeStore.rows = [{"url": "https://youtu.be/dup", "title": "Old Song",
                           "file": "/home/u/Downloads/Tuneget/Old Song.mp3",
                           "size": 10, "done_at": 1700000000}]
        code, out, _ = run(["https://youtu.be/dup", "-y"])
        self.assertIn("Already in your library", out)
        self.assertIn("/home/u/Downloads/Tuneget/Old Song.mp3", out)
        self.assertIn("--again", out)


class TestJsonContract(unittest.TestCase):
    def test_preview_json_unchanged_shape(self):
        code, out, _ = run(["preview", "https://youtu.be/aaaaaaaaaaa", "--json"])
        data = json.loads(out)
        self.assertEqual(list(data), ["items"])
        self.assertEqual(data["items"][0]["kind"], "playlist")
        self.assertNotIn("\x1b[", out)

    def test_get_json_events_unchanged_shape(self):
        code, out, _ = run(["get", "https://youtu.be/aaaaaaaaaaa", "-y",
                            "--json-events"])
        events = [json.loads(line) for line in out.strip().splitlines()]
        self.assertEqual(events[0]["event"], "queued")
        self.assertEqual(set(events[0]), {"event", "added", "errors", "skipped"})
        self.assertEqual(events[-1]["event"], "finished")
        self.assertIn("jobs", events[-1])


class TestCommands(unittest.TestCase):
    def setUp(self):
        FakeStore.rows = [{"url": "https://youtu.be/aaaaaaaaaaa",
                           "title": "First Song", "file": __file__,
                           "size": 4096, "done_at": 1700000000}]
        FakeStore.queue_specs = []

    def test_library_and_doctor_aliases_plain(self):
        for argv in (["library"], ["history"], ["doctor"], ["health"],
                     ["search", "lofi"], ["preview", "https://youtu.be/x"],
                     ["queue"]):
            code, out, _ = run(argv)
            self.assertEqual(code, 0, argv)
            self.assertNotIn("\x1b[", out, argv)   # piped = plain, no ANSI

    def test_no_args_non_tty_prints_help_no_hang(self):
        code, out, _ = run([])
        self.assertEqual(code, 0)
        self.assertIn("tg <url>", out)

    def test_tui_non_tty_prints_help_no_hang(self):
        code, out, _ = run(["tui"])
        self.assertEqual(code, 0)
        self.assertIn("tuneget", out)

    def test_arabic_labels(self):
        code, out, _ = run(["--lang", "ar", "doctor"])
        self.assertIn("فحص الجهاز", out)
        code, out, _ = run(["library", "--lang", "ar"])
        self.assertIn("المكتبة", out)

    def test_paste_no_clipboard_is_friendly_error(self):
        orig = term.read_clipboard
        term.read_clipboard = lambda: "no links here"
        try:
            code, out, err = run(["paste", "-y"])
        finally:
            term.read_clipboard = orig
        self.assertEqual(code, 1)
        self.assertIn("clipboard", (out + err).lower())

    def test_paste_downloads_clipboard_link(self):
        orig = term.read_clipboard
        term.read_clipboard = lambda: "listen: https://youtu.be/aaaaaaaaaaa !"
        try:
            code, out, _ = run(["paste", "-y"])
        finally:
            term.read_clipboard = orig
        self.assertEqual(code, 0)
        self.assertEqual(FakeManager.last.call[0],
                         ["https://youtu.be/aaaaaaaaaaa"])

    def test_retry_missing_and_queue(self):
        FakeStore.rows = [{"url": "https://youtu.be/gone", "title": "Gone",
                           "file": "/nonexistent/gone.mp3", "size": 1,
                           "done_at": 1700000000}]
        FakeStore.queue_specs = [{"url": "https://youtu.be/queued",
                                  "title": "Queued"}]
        code, out, _ = run(["retry"])
        self.assertEqual(code, 0)
        self.assertEqual(sorted(FakeManager.last.call[0]),
                         ["https://youtu.be/gone", "https://youtu.be/queued"])
        self.assertTrue(FakeManager.last.call[4].get("force"))

    def test_retry_nothing(self):
        FakeStore.rows, FakeStore.queue_specs = [], []
        code, out, _ = run(["retry"])
        self.assertEqual(code, 0)
        self.assertIn("Nothing to retry", out)


class TestTerm(unittest.TestCase):
    def test_extract_urls(self):
        urls = term.extract_urls(
            "a https://youtu.be/abc, b open.spotify.com/track/xyz. c nope")
        self.assertEqual(urls, ["https://youtu.be/abc",
                                "https://open.spotify.com/track/xyz"])

    def test_presets(self):
        self.assertEqual(term.preset_template("clean"), "%(title)s")
        with self.assertRaises(ValueError):
            term.preset_template("nope")

    def test_error_hints(self):
        self.assertIn("cookies", term.hint_for("confirm you are not a bot"))
        self.assertIn("ffmpeg", term.hint_for("ffmpeg not found"))
        self.assertIn("doctor", term.hint_for("whatever"))

    def test_plain_render_no_ansi(self):
        text = term.render_text(term.queue_table(
            [{"title": "Song", "state": "downloading", "pct": 42,
              "speed": 1048576, "eta": 65}]))
        self.assertIn("42.0%", text)
        self.assertIn("1.0 MB/s", text)
        self.assertNotIn("\x1b[", text)

    def test_notify_noop_without_tool(self):
        orig = term.shutil.which
        term.shutil.which = lambda name: None
        try:
            self.assertFalse(term.notify("Tuneget", "done"))
        finally:
            term.shutil.which = orig


class TestTuiState(unittest.TestCase):
    def test_navigation_and_shortcuts(self):
        st = tui.State()
        tui.handle_key(st, "j")
        self.assertEqual(st.menu_index, 1)
        tui.handle_key(st, "k")
        self.assertEqual(st.menu_index, 0)
        self.assertEqual(tui.handle_key(st, "l"), "library")
        self.assertEqual(st.screen, "library")
        tui.handle_key(st, "q")                    # back, not quit
        self.assertTrue(st.running)
        self.assertEqual(tui.handle_key(st, "h"), "doctor")
        tui.handle_key(st, "esc")
        self.assertEqual(tui.handle_key(st, "q"), "quit")
        self.assertFalse(st.running)

    @unittest.skipUnless(term.HAVE_RICH,
                         "rich is external; not installed here")
    def test_language_toggle(self):
        st = tui.State()
        tui.handle_key(st, "a")
        self.assertEqual(st.lang, "ar")
        self.assertIn("تنزيل", term.render_text(tui.render(st)))

    def test_picker_flow(self):
        st = tui.State(screen="picker", items=[
            {"title": "One", "url": "u1", "duration": 60},
            {"title": "Two", "url": "u2", "duration": 70}])
        tui.handle_key(st, " ")                    # all preselected: drop 1st
        self.assertEqual(st.chosen_urls(), ["u2"])
        tui.handle_key(st, "j"); tui.handle_key(st, " ")   # drop 2nd too
        tui.handle_key(st, "k"); tui.handle_key(st, " ")   # re-pick first
        self.assertEqual(st.chosen_urls(), ["u1"])
        tui.handle_key(st, "m")                    # audio
        tui.handle_key(st, "right")                # m4a
        tui.handle_key(st, "c")                    # chapters off
        tui.handle_key(st, "u")                    # subs en
        tui.handle_key(st, "t")                    # schedule 01:00
        tui.handle_key(st, "x")                    # speed limit
        o = st.download_opts()
        self.assertEqual((o["mode"], o["format"], o["chapters"], o["subs"],
                          o["at"], o["limit"]),
                         ("audio", "m4a", False, "en", "01:00", 2000))
        self.assertEqual(tui.handle_key(st, "enter"), "confirm-download")
        self.assertEqual(st.screen, "queue")

    @unittest.skipUnless(term.HAVE_RICH,
                         "rich is external; not installed here")
    def test_dashboard_render(self):
        text = term.render_text(tui.render(tui.State()))
        for word in ("Download", "Preview", "Library", "Doctor"):
            self.assertIn(word, text)


if __name__ == "__main__":
    unittest.main()


class TestShortCommands(unittest.TestCase):
    def test_tune_audio_subcommand(self):
        code, out, _ = run(["audio", "https://youtu.be/aaaaaaaaaaa", "-y"])
        self.assertEqual(code, 0)
        self.assertEqual(FakeManager.last.call[1], "audio")

    def test_tune_playlist_subcommand(self):
        code, out, _ = run(["playlist", "https://youtube.com/playlist?list=x", "-y"])
        self.assertEqual(code, 0)
        self.assertEqual(FakeManager.last.call[1], "video")

    def test_entry_points_declared(self):
        import pathlib
        py = (pathlib.Path(__file__).parent.parent / "pyproject.toml").read_text()
        for name in ("tune", "tg", "tuneget"):
            self.assertIn('%s = "tuneget.cli:main"' % name, py)
        self.assertIn('version = "1.7.4"', py)


class TestSmartPicker(unittest.TestCase):
    def _st(self, **kw):
        items = [{"title": "Video %d" % i, "url": "u%d" % i, "duration": 200}
                 for i in range(1, 21)]
        st = tui.State(screen="picker", title="Demo Playlist",
                       kind="playlist", folder="/tmp/Tuneget", items=items,
                       selected=set(range(20)), explicit_selection=True,
                       formats=[{"height": 1080, "fps": 30, "size": 50000000},
                                {"height": 720, "size": 25000000},
                                {"height": 360, "size": 8000000}], **kw)
        return st

    def test_quality_options_carry_sizes(self):
        opts = self._st().quality_options()
        self.assertEqual(opts[0][0], "best")
        self.assertIn("1080p", opts[0][1])
        self.assertEqual(opts[1], ("1080", "1080p 30 fps", 50000000))
        self.assertEqual([o[0] for o in opts], ["best", "1080", "720", "360"])

    def test_parse_selection_range_items_all_none(self):
        self.assertEqual(tui.parse_selection("1-3,5,10-12", 20),
                         {0, 1, 2, 4, 9, 10, 11})
        self.assertEqual(tui.parse_selection("all", 3), {0, 1, 2})
        self.assertEqual(tui.parse_selection("none", 3), set())
        self.assertIsNone(tui.parse_selection("banana", 3))
        self.assertEqual(tui.parse_selection("18-99", 20), {17, 18, 19})

    def test_range_and_folder_prompts_and_approve(self):
        st = self._st()
        self.assertEqual(tui.handle_key(st, "R"), "range-prompt")
        st.selected = tui.parse_selection("2-4", len(st.items))
        self.assertEqual(st.chosen_urls(), ["u2", "u3", "u4"])
        self.assertEqual(tui.handle_key(st, "o"), "folder-prompt")
        st.folder = "/tmp/Music"
        self.assertEqual(st.download_opts()["folder"], "/tmp/Music")
        self.assertEqual(tui.handle_key(st, "enter"), "confirm-download")

    def test_none_selected_blocks_enter_and_a_toggles(self):
        st = self._st()
        tui.handle_key(st, "A")                    # all -> none
        self.assertEqual(st.selected_count(), 0)
        self.assertIsNone(tui.handle_key(st, "enter"))   # approve blocked
        self.assertIn("Nothing selected", st.message)
        tui.handle_key(st, "A")                    # none -> all
        self.assertEqual(st.selected_count(), 20)

    def test_space_from_implicit_all_deselects_one(self):
        st = tui.State(screen="picker", items=[
            {"title": "One", "url": "u1"}, {"title": "Two", "url": "u2"}])
        tui.handle_key(st, " ")
        self.assertEqual(st.chosen_urls(), ["u2"])

    def test_format_bitrate_container_keys(self):
        st = self._st()
        tui.handle_key(st, "f")                    # video: mp4 -> mkv
        self.assertEqual(st.download_opts()["container"], "mkv")
        tui.handle_key(st, "m")                    # audio
        tui.handle_key(st, "f")                    # mp3 -> m4a
        tui.handle_key(st, "b")                    # 192 -> 256
        o = st.download_opts()
        self.assertEqual((o["mode"], o["format"], o["bitrate"]),
                         ("audio", "m4a", "256"))
        self.assertGreater(st.est_audio_bytes(), 0)

    @unittest.skipUnless(term.HAVE_RICH,
                         "rich is external; not installed here")
    def test_picker_panel_shows_everything(self):
        text = term.render_text(tui.picker_panel(self._st()), width=110)
        for word in ("Demo Playlist", "20 items", "Video", "Audio",
                     "1080p", "47.7 MB", "mp4", "/tmp/Tuneget",
                     "approve & download 20", "20 of 20 selected",
                     "R range"):
            self.assertIn(word, text)

    @unittest.skipUnless(term.HAVE_RICH,
                         "rich is external; not installed here")
    def test_picker_is_default_on_tty_and_yes_skips(self):
        import types as _t
        from unittest import mock
        picked = {}

        def fake_pick(urls, a, lang):
            picked["urls"] = urls
            a.quality, a.format, a.bitrate, a.out = "720", "mp3", "192", "/tmp/X"
            return urls, "video", {}

        tty = _t.SimpleNamespace(isatty=lambda: True,
                                 write=lambda s: len(s), flush=lambda: None)
        with mock.patch.object(cli, "cmd_pick", fake_pick), \
                mock.patch.object(sys, "stdin", tty), \
                mock.patch.object(sys, "stdout", tty):
            code = cli.main(["https://youtu.be/aaaaaaaaaaa"])
        self.assertEqual(code, 0)
        self.assertEqual(picked["urls"], ["https://youtu.be/aaaaaaaaaaa"])
        self.assertEqual(FakeManager.last.call[2], "720")
        picked.clear()
        with mock.patch.object(cli, "cmd_pick", fake_pick), \
                mock.patch.object(sys, "stdin", tty), \
                mock.patch.object(sys, "stdout", tty):
            cli.main(["https://youtu.be/aaaaaaaaaaa", "-y"])
        self.assertEqual(picked, {})               # -y = no questions
