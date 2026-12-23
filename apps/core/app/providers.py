from __future__ import annotations

import base64
import os
from typing import Any

import httpx


def is_youtube_music_url(url: str) -> bool:
    return "music.youtube.com" in url.lower()


def spotify_configured() -> bool:
    return bool(os.getenv("SPOTIFY_CLIENT_ID") and os.getenv("SPOTIFY_CLIENT_SECRET"))


def resolve_spotify(url: str) -> dict[str, Any]:
    if not spotify_configured():
        raise RuntimeError("Set SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET to resolve Spotify metadata")
    token_value = base64.b64encode(f"{os.environ['SPOTIFY_CLIENT_ID']}:{os.environ['SPOTIFY_CLIENT_SECRET']}".encode()).decode()
    with httpx.Client(timeout=20) as client:
        token_response = client.post("https://accounts.spotify.com/api/token", headers={"Authorization": f"Basic {token_value}"}, data={"grant_type": "client_credentials"})
        token_response.raise_for_status()
        token = token_response.json()["access_token"]
        item_id = url.rstrip("/").split("/")[-1].split("?")[0]
        response = client.get(f"https://api.spotify.com/v1/tracks/{item_id}", headers={"Authorization": f"Bearer {token}"})
        response.raise_for_status()
        track = response.json()
    return {"title": track.get("name"), "artist": ", ".join(item.get("name", "") for item in track.get("artists", [])), "album": track.get("album", {}).get("name"), "track_number": track.get("track_number"), "duration_ms": track.get("duration_ms"), "cover_art": (track.get("album", {}).get("images") or [{}])[0].get("url")}


def refresh_media_server(kind: str) -> dict[str, str]:
    base_url = os.getenv(f"{kind.upper()}_URL")
    token = os.getenv(f"{kind.upper()}_TOKEN")
    if not base_url or not token:
        raise RuntimeError(f"Set {kind.upper()}_URL and {kind.upper()}_TOKEN to enable refresh")
    endpoint = "/Library/Refresh" if kind.lower() == "jellyfin" else "/library/sections/1/refresh"
    headers = {"X-Emby-Token": token} if kind.lower() == "jellyfin" else {"X-Plex-Token": token}
    with httpx.Client(timeout=20) as client:
        response = client.post(f"{base_url.rstrip('/')}{endpoint}", headers=headers)
        response.raise_for_status()
    return {"server": kind.lower(), "status": "refresh requested"}
