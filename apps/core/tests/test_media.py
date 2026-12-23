from pathlib import Path

from fastapi.testclient import TestClient

from app import main


class FakeYoutubeDL:
    def __init__(self, options):
        self.options = options

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def extract_info(self, _url, download=False):
        assert download is False
        return {
            "id": "video-1",
            "title": "Test video",
            "formats": [{"format_id": "18", "height": 360, "fps": 30, "vcodec": "avc1", "acodec": "mp4a", "filesize": 1024}],
            "chapters": [{"start_time": 0, "end_time": 10, "title": "Intro"}],
            "subtitles": {"en": [{}]},
            "automatic_captions": {"ar": [{}]},
        }

    def download(self, urls):
        Path(self.options["outtmpl"].replace("%(title)s", "Test video").replace("%(ext)s", "mp4")).write_bytes(b"test")


def test_analyze_normalizes_real_extractor_data(monkeypatch):
    monkeypatch.setattr(main.yt_dlp, "YoutubeDL", FakeYoutubeDL)
    response = TestClient(main.create_app()).post("/api/v1/analyze", json={"url": "https://example.test/video"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["formats"][0]["id"] == "18"
    assert payload["formats"][0]["label"].startswith("360p")
    assert payload["subtitles"] == ["en"]
    assert payload["automatic_captions"] == ["ar"]