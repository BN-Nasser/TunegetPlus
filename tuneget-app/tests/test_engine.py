import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tuneget import core
from tuneget.store import Store

class TestLinks(unittest.TestCase):
    def test_bare_id(self):
        self.assertEqual(core.split_links("jNQXAC9IVRw"), ["https://www.youtube.com/watch?v=jNQXAC9IVRw"])
    def test_split(self):
        self.assertEqual(len(core.split_links("https://a.b/1, https://a.b/2\nhttps://a.b/3")), 3)
    def test_import(self):
        urls, res = core.parse_import_list("# note\nhttps://a.b/1\nnope\n")
        self.assertEqual(urls, ["https://a.b/1"])
        self.assertEqual(res[1]["status"], "invalid")

class TestThumbnails(unittest.TestCase):
    """Preview bug: every playlist row must carry a real thumbnail."""
    def test_id_fallback(self):
        self.assertEqual(core.thumb_of({"id": "jNQXAC9IVRw"}),
                         "https://i.ytimg.com/vi/jNQXAC9IVRw/hqdefault.jpg")
    def test_entry_view_thumb_and_url(self):
        e = core.entry_view({"id": "jNQXAC9IVRw", "title": "Me at the zoo", "duration": 19}, 1)
        self.assertTrue(e["thumb"].endswith("/mqdefault.jpg"))
        self.assertEqual(e["url"], "https://www.youtube.com/watch?v=jNQXAC9IVRw")
        self.assertEqual(e["index"], 1)
    def test_explicit_thumb_wins(self):
        self.assertEqual(core.thumb_of({"id": "jNQXAC9IVRw", "thumbnail": "https://x/y.jpg"}), "https://x/y.jpg")
    def test_no_thumb(self):
        self.assertIsNone(core.thumb_of({"title": "x"}))

class TestOpts(unittest.TestCase):
    def setUp(self):
        self.mgr = core.Manager.__new__(core.Manager)
        self.tmp = tempfile.mkdtemp()
    def job(self, **opts):
        return core.Job("https://youtube.com/watch?v=jNQXAC9IVRw", "t", opts.pop("mode", "video"),
                        opts.pop("quality", "720"), "mp3", "192", self.tmp, opts=opts)
    def test_quality_selector(self):
        o = self.mgr._opts(self.job())
        self.assertIn("[height<=720]", o["format"])
    def test_audio(self):
        o = self.mgr._opts(self.job(mode="audio"))
        self.assertEqual(o["format"], "bestaudio/best")
    def test_sponsorblock_remove(self):
        o = self.mgr._opts(self.job(sponsorblock="remove"))
        keys = [p["key"] for p in o["postprocessors"]]
        self.assertIn("SponsorBlock", keys); self.assertIn("ModifyChapters", keys)
    def test_template_sanitised(self):
        o = self.mgr._opts(self.job(filename_template="../%(uploader)s - %(title)s"))
        self.assertNotIn("..", os.path.basename(o["outtmpl"]))
        self.assertTrue(o["outtmpl"].endswith(".%(ext)s"))
    def test_trim_and_fragments_and_proxy(self):
        o = self.mgr._opts(self.job(trim="01:30-04:00", concurrent_fragments=4, proxy="socks5://127.0.0.1:1080"))
        self.assertEqual(o["concurrent_fragment_downloads"], 4)
        self.assertEqual(o["proxy"], "socks5://127.0.0.1:1080")
        rng = list(o["download_ranges"]({}, None))[0]
        self.assertEqual((rng["start_time"], rng["end_time"]), (90, 240))
    def test_job_view_contract(self):
        v = self.job().view()
        for k in ("id", "title", "state", "pct", "speed", "eta", "file", "error", "mode", "quality", "outdir"):
            self.assertIn(k, v)

class TestStore(unittest.TestCase):
    def test_history_dedupe_and_queue(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(os.path.join(d, "t.db"))
            f = os.path.join(d, "a.mp4"); open(f, "w").write("x")
            st.add_history("https://a.b/1", "A", f, "video", 1)
            self.assertTrue(st.in_history("https://a.b/1"))
            self.assertFalse(st.in_history("https://a.b/2"))
            st.save_queue([(1, {"url": "u", "title": "t"})])
            self.assertEqual(st.load_queue()[0]["url"], "u")

if __name__ == "__main__":
    unittest.main()
