"""1.7.8: collapsible playlist groups with per-video progress,
organized queue (filters, expand/collapse all) on desktop + Android."""
import os
import unittest

from tuneget import __version__, core

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class DesktopQueue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("tuneget-app", "tuneget", "web", "index.html")

    def test_collapsible_groups(self):
        for token in ("togGroup", "isClosed", "aria-expanded",
                      "closed", "Expand all", "Collapse all"):
            self.assertIn(token, self.html)

    def test_filters_and_pills(self):
        for token in ("setQFilter", "qchip", "gpill", "downloading",
                      "waiting", "failed", "complete"):
            self.assertIn(token, self.html)

    def test_per_video_progress_numbered(self):
        self.assertIn("jobHTML(j,i+1)", self.html)
        self.assertIn("jidx", self.html)
        self.assertIn("jthumb", self.html)
        # large/finished playlists start folded
        self.assertIn("n>8||done===n", self.html)

    def test_fold_choices_remembered(self):
        self.assertIn("tg_col", self.html)
        self.assertIn("tg_open", self.html)


class MobileQueue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("mobile", "www", "index.html")

    def test_collapsible_groups(self):
        for token in ("qToggle", "qIsClosed", "qExpandAll",
                      "qCollapseAll", "qgroup", "aria-expanded"):
            self.assertIn(token, self.html)

    def test_filters_bilingual(self):
        for token in ("qSetFilter", "qAll:'All'", "qAll:'الكل'",
                      "اطوِ الكل", "Expand all" if False else "qExpand:'Expand all'"):
            self.assertIn(token, self.html)

    def test_youtube_playlist_grouped_real_titles(self):
        self.assertIn("group:previewData.title", self.html)
        self.assertIn("title:e.title||e.url", self.html)
        self.assertIn("playlistId:gid", self.html)

    def test_per_item_progress_numbered(self):
        self.assertIn("jobRow(j,i+1)", self.html)
        self.assertIn("n>8||done===n", self.html)


class CoreThumbs(unittest.TestCase):
    def test_job_view_carries_thumb(self):
        j = core.Job("https://youtu.be/x", "01. T", "video", "best",
                     "mp3", "192", "/tmp", group="Playlist: P",
                     meta={"thumb": "https://img/x.jpg"})
        v = j.view()
        self.assertEqual(v["thumb"], "https://img/x.jpg")
        self.assertEqual(v["group"], "Playlist: P")

    def test_job_view_no_meta(self):
        j = core.Job("https://youtu.be/x", "T", "video", "best",
                     "mp3", "192", "/tmp")
        self.assertIsNone(j.view()["thumb"])

    def test_version(self):
        self.assertEqual(__version__, "1.7.8")


if __name__ == "__main__":
    unittest.main()
