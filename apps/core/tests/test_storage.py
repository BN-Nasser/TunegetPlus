def test_media_storage_round_trip(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("VIDFLOW_DB_PATH", str(tmp_path / "vidflow.db"))
    from app.storage import MediaStorage

    storage = MediaStorage()
    storage.enqueue("https://example.test/video", "Example")
    assert storage.queue()[0]["url"] == "https://example.test/video"
    storage.complete("https://example.test/video", "Example", "/tmp/example.mp4")
    assert storage.queue() == []
    assert storage.history()[0]["file_path"] == "/tmp/example.mp4"