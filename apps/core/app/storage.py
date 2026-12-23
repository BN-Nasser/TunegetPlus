from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Any


class MediaStorage:
    def __init__(self) -> None:
        location = Path(os.getenv("VIDFLOW_DB_PATH", Path.home() / ".local" / "share" / "VidFlow" / "vidflow.db")).expanduser()
        location.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(location, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = Lock()
        with self.connection:
            self.connection.execute("CREATE TABLE IF NOT EXISTS queue (url TEXT PRIMARY KEY, title TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS history (url TEXT PRIMARY KEY, title TEXT NOT NULL, file_path TEXT NOT NULL, completed_at TEXT DEFAULT CURRENT_TIMESTAMP)")

    def enqueue(self, url: str, title: str) -> None:
        with self.lock, self.connection:
            self.connection.execute("INSERT OR REPLACE INTO queue(url, title, status) VALUES (?, ?, 'queued')", (url, title))

    def complete(self, url: str, title: str, file_path: str) -> None:
        with self.lock, self.connection:
            self.connection.execute("DELETE FROM queue WHERE url = ?", (url,))
            self.connection.execute("INSERT OR REPLACE INTO history(url, title, file_path) VALUES (?, ?, ?)", (url, title, file_path))

    def queue(self) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(row) for row in self.connection.execute("SELECT url, title, status, created_at FROM queue ORDER BY created_at")]

    def history(self) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(row) for row in self.connection.execute("SELECT url, title, file_path, completed_at FROM history ORDER BY completed_at DESC")]
