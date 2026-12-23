from fastapi.testclient import TestClient

from app.main import create_app


def test_health_reports_tool_contract() -> None:
    response = TestClient(create_app()).get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert set(payload["tools"]) == {"ffmpeg", "ffprobe", "yt-dlp"}
    assert all("present" in status for status in payload["tools"].values())


def test_capabilities_include_download_engine() -> None:
    payload = TestClient(create_app()).get("/api/v1/capabilities").json()
    assert payload == {"providers": ["yt-dlp"], "downloads": True, "history": True}