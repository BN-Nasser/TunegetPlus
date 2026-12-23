from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import yt_dlp


YTDLP_YOUTUBE_OPTIONS = {"extractor_args": {"youtube": {"player_client": ["android"]}}}


def extract_flat_entries(url: str) -> list[dict[str, Any]]:
    options = {"extract_flat": "in_playlist", "skip_download": True, "quiet": True}
    with yt_dlp.YoutubeDL(options) as downloader:
        info = downloader.extract_info(url, download=False)
    entries = info.get("entries") if isinstance(info, dict) else None
    return [entry for entry in entries or [] if isinstance(entry, dict)]


def _size_label(size: object) -> str:
    if not isinstance(size, (int, float)) or size <= 0:
        return "size unknown"
    units = ("B", "KB", "MB", "GB")
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}"
        value /= 1024
    return "size unknown"


def normalize_format(format_info: dict[str, Any]) -> dict[str, Any]:
    height = format_info.get("height")
    fps = format_info.get("fps")
    vcodec = format_info.get("vcodec") or "none"
    acodec = format_info.get("acodec") or "none"
    size = format_info.get("filesize") or format_info.get("filesize_approx")
    dimensions = f"{height}p" if height else format_info.get("resolution") or "audio"
    label = f"{dimensions}"
    if fps:
        label += f" · {fps:g} fps"
    label += f" · {vcodec} + {acodec} · {_size_label(size)}"
    return {
        "id": str(format_info.get("format_id", "best")),
        "height": height,
        "fps": fps,
        "vcodec": vcodec,
        "acodec": acodec,
        "filesize": format_info.get("filesize"),
        "filesize_approx": format_info.get("filesize_approx"),
        "label": label,
    }


def normalize_formats(info: dict[str, Any]) -> list[dict[str, Any]]:
    formats = [item for item in info.get("formats", []) if isinstance(item, dict)]
    return [normalize_format(item) for item in formats if item.get("format_id")]


def normalize_subtitles(info: dict[str, Any], key: str) -> list[str]:
    value = info.get(key) or {}
    return sorted(str(language) for language in value if language)