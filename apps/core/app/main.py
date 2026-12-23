from __future__ import annotations

import os
import shutil
import asyncio
import threading
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import yt_dlp
from .phase7a import (
    ChapterRangeRequest,
    ChapterRangeResponse,
    ImportListRequest,
    ImportListResponse,
    Phase7AStore,
    ScheduledJob,
    Subscription,
    SubscriptionCreate,
    chapter_ranges,
    parse_import_list,
)
from .subscriptions import extract_flat_entries, new_subscription_ids
from .media import YTDLP_YOUTUBE_OPTIONS, normalize_formats, normalize_subtitles
from .storage import MediaStorage
from .providers import is_youtube_music_url, resolve_spotify, refresh_media_server

API_VERSION = "v1"


class ToolStatus(BaseModel):
    present: bool
    version: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    tools: dict[str, ToolStatus]


class CapabilitiesResponse(BaseModel):
    providers: list[str]
    downloads: bool
    history: bool


class AnalyzeRequest(BaseModel):
    url: str


class AnalyzeResponse(BaseModel):
    id: str
    title: str
    url: str
    is_playlist: bool
    entries: list[dict[str, object]]
    formats: list[dict[str, object]]
    chapters: list[dict[str, object]]
    subtitles: list[str]
    automatic_captions: list[str]


class DownloadRequest(BaseModel):
    url: str
    format_id: str = "bestvideo+bestaudio/best"
    output_dir: str | None = None
    mode: Literal["video", "audio"] = "video"
    chapters_enabled: bool = False
    subtitles_enabled: bool = False
    subtitles_langs: list[str] = []
    chapter_ranges: list[tuple[float, float]] = []


class DownloadResponse(BaseModel):
    job_id: str
    status: Literal["queued"]


class DownloadJob:
    def __init__(self, job_id: str, request: DownloadRequest) -> None:
        self.job_id = job_id
        self.request = request
        self.cancel = threading.Event()
        self.pause = threading.Event()
        self.status = "queued"


class EventHub:
    def __init__(self) -> None:
        self.clients: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, object]]]] = set()

    async def connect(self) -> asyncio.Queue[dict[str, object]]:
        queue: asyncio.Queue[dict[str, object]] = asyncio.Queue()
        self.clients.add((asyncio.get_running_loop(), queue))
        return queue

    def disconnect(self, queue: asyncio.Queue[dict[str, object]]) -> None:
        self.clients = {(loop, item) for loop, item in self.clients if item is not queue}

    def publish(self, event: dict[str, object]) -> None:
        for loop, queue in tuple(self.clients):
            loop.call_soon_threadsafe(queue.put_nowait, event)


def _tool_status(command: str) -> ToolStatus:
    path = shutil.which(command)
    if not path:
        return ToolStatus(present=False)
    version = None
    try:
        import subprocess
        result = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=2)
        version = (result.stdout or result.stderr).splitlines()[0].strip() or None
    except (OSError, subprocess.SubprocessError):
        pass
    return ToolStatus(present=True, version=version)


def create_app() -> FastAPI:
    app = FastAPI(title="VidFlow Sidecar", version="0.1.0")
    phase7a = Phase7AStore()
    storage = MediaStorage()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173", "file://"],
        allow_methods=["GET", "POST"],
        allow_headers=["X-VidFlow-Token", "Content-Type"],
    )
    executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="vidflow-download")
    jobs: dict[str, DownloadJob] = {}
    events = EventHub()

    @app.middleware("http")
    async def require_token(request, call_next):
        expected = os.getenv("VIDFLOW_SIDECAR_TOKEN")
        if expected and request.url.path.startswith("/api/") and request.headers.get("X-VidFlow-Token") != expected:
            raise HTTPException(status_code=401, detail="Invalid sidecar token")
        return await call_next(request)

    @app.get(f"/api/{API_VERSION}/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", version="0.1.0", tools={"ffmpeg": _tool_status("ffmpeg"), "ffprobe": _tool_status("ffprobe"), "yt-dlp": _tool_status("yt-dlp")})

    @app.get(f"/api/{API_VERSION}/capabilities", response_model=CapabilitiesResponse)
    async def capabilities() -> CapabilitiesResponse:
        return CapabilitiesResponse(providers=["yt-dlp"], downloads=True, history=True)

    @app.get(f"/api/{API_VERSION}/providers")
    async def providers() -> dict[str, object]:
        return {"youtube_music": True, "spotify_metadata": bool(os.getenv("SPOTIFY_CLIENT_ID") and os.getenv("SPOTIFY_CLIENT_SECRET")), "generic_yt_dlp": True}

    @app.post(f"/api/{API_VERSION}/providers/spotify/resolve")
    async def spotify_resolve(request: AnalyzeRequest) -> dict[str, object]:
        try:
            return resolve_spotify(request.url)
        except Exception as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.post(f"/api/{API_VERSION}/media-servers/{{kind}}/refresh")
    async def media_server_refresh(kind: str) -> dict[str, str]:
        if kind.lower() not in {"jellyfin", "plex"}:
            raise HTTPException(status_code=404, detail="Unsupported media server")
        try:
            return refresh_media_server(kind)
        except Exception as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.get(f"/api/{API_VERSION}/hardware")
    async def hardware() -> dict[str, object]:
        encoders = shutil.which("ffmpeg")
        output = subprocess.run([encoders, "-hide_banner", "-encoders"], capture_output=True, text=True) if encoders else None
        text = output.stdout if output else ""
        return {"nvenc": "nvenc" in text.lower(), "vaapi": "vaapi" in text.lower()}

    @app.get(f"/api/{API_VERSION}/queue")
    async def queue() -> list[dict[str, object]]:
        return storage.queue()

    @app.get(f"/api/{API_VERSION}/history")
    async def history() -> list[dict[str, object]]:
        return storage.history()

    @app.post(f"/api/{API_VERSION}/analyze", response_model=AnalyzeResponse)
    async def analyze(request: AnalyzeRequest) -> AnalyzeResponse:
        try:
            with yt_dlp.YoutubeDL({**YTDLP_YOUTUBE_OPTIONS, "quiet": True, "skip_download": True, "noplaylist": False}) as downloader:
                info = await asyncio.to_thread(downloader.extract_info, request.url, download=False)
        except Exception as error:
            raise HTTPException(status_code=422, detail=f"Could not analyze URL: {error}") from error
        if not isinstance(info, dict):
            raise HTTPException(status_code=422, detail="Extractor returned no media information")
        is_playlist = bool(info.get("_type") == "playlist" or info.get("entries"))
        if is_playlist and not info.get("formats"):
            flat_entries = extract_flat_entries(request.url)
            return AnalyzeResponse(
                id=str(info.get("id", request.url)), title=str(info.get("title", "Playlist")), url=request.url,
                is_playlist=True, entries=flat_entries, formats=[], chapters=[], subtitles=[], automatic_captions=[],
            )
        return AnalyzeResponse(
            id=str(info.get("id", request.url)), title=str(info.get("title", request.url)), url=request.url,
            is_playlist=is_playlist, entries=[], formats=normalize_formats(info), chapters=info.get("chapters") or [],
            subtitles=normalize_subtitles(info, "subtitles"), automatic_captions=normalize_subtitles(info, "automatic_captions"),
        )

    def run_download(job: DownloadJob, request: DownloadRequest) -> None:
        output_dir = Path(request.output_dir or (Path.home() / "Downloads" / "VidFlow")).expanduser()
        output_dir.mkdir(parents=True, exist_ok=True)
        output_file: str | None = None

        def progress_hook(data: dict[str, object]) -> None:
            nonlocal output_file
            status = str(data.get("status", "downloading"))
            if job.cancel.is_set():
                raise yt_dlp.utils.DownloadCancelled()
            while job.pause.is_set() and not job.cancel.is_set():
                job.status = "paused"
                events.publish({"job_id": job.job_id, "status": "paused"})
                job.pause.wait(0.25)
            if job.cancel.is_set():
                raise yt_dlp.utils.DownloadCancelled()
            job.status = "downloading"
            if status == "finished" and isinstance(data.get("filename"), str):
                output_file = data["filename"]
            events.publish({"job_id": job.job_id, "status": status, "downloaded_bytes": data.get("downloaded_bytes", 0), "total_bytes": data.get("total_bytes") or data.get("total_bytes_estimate"), "speed": data.get("speed"), "eta": data.get("eta")})

        options: dict[str, object] = {**YTDLP_YOUTUBE_OPTIONS, "format": request.format_id, "outtmpl": str(output_dir / "%(title)s.%(ext)s"), "progress_hooks": [progress_hook], "noplaylist": True, "quiet": True}
        postprocessors: list[dict[str, object]] = []
        if request.chapters_enabled:
            postprocessors.append({"key": "FFmpegMetadata", "add_chapters": True})
        if request.subtitles_enabled:
            options.update({"writesubtitles": True, "writeautomaticsub": False, "subtitleslangs": request.subtitles_langs or ["en"], "embedsubtitles": True})
        if request.chapter_ranges:
            options["download_ranges"] = yt_dlp.utils.download_range_func(None, [(start, end) for start, end in request.chapter_ranges])
        if request.mode == "audio":
            options.update({"format": "bestaudio/best"})
            postprocessors.append({"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"})
        if postprocessors:
            options["postprocessors"] = postprocessors
        try:
            job.status = "downloading"
            events.publish({"job_id": job.job_id, "status": "started"})
            def postprocess_hook(data: dict[str, object]) -> None:
                nonlocal output_file
                if data.get("status") == "finished" and isinstance(data.get("filename"), str):
                    output_file = data["filename"]
            options["postprocessor_hooks"] = [postprocess_hook]
            with yt_dlp.YoutubeDL(options) as downloader:
                downloader.download([request.url])
            if output_file and Path(output_file).exists():
                probe = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", output_file], capture_output=True, text=True, timeout=30)
                chapter_count = len(__import__("json").loads(probe.stdout or "{}").get("chapters", [])) if probe.returncode == 0 else 0
                storage.complete(request.url, request.url, output_file)
                events.publish({"job_id": job.job_id, "status": "verified", "file": output_file, "chapters_embedded": chapter_count > 0, "chapter_count": chapter_count})
            job.status = "finished"
            events.publish({"job_id": job.job_id, "status": "finished"})
        except Exception as error:
            job.status = "cancelled" if job.cancel.is_set() else "error"
            if job.cancel.is_set():
                for partial in output_dir.glob("*.part"):
                    partial.unlink(missing_ok=True)
            events.publish({"job_id": job.job_id, "status": job.status, "error": str(error)})

    @app.post(f"/api/{API_VERSION}/downloads", response_model=DownloadResponse)
    async def start_download(request: DownloadRequest) -> DownloadResponse:
        active_jobs = sum(job.status in {"queued", "downloading"} for job in jobs.values())
        if active_jobs >= 3:
            raise HTTPException(status_code=409, detail="Download worker pool is full (3 active jobs)")
        job_id = f"job-{len(jobs) + 1}"
        job = DownloadJob(job_id, request)
        jobs[job_id] = job
        storage.enqueue(request.url, request.url)
        executor.submit(run_download, job, request)
        return DownloadResponse(job_id=job_id, status="queued")

    @app.post(f"/api/{API_VERSION}/downloads/{{job_id}}/retry", response_model=DownloadResponse)
    async def retry_download(job_id: str) -> DownloadResponse:
        previous = jobs.get(job_id)
        if not previous or previous.status not in {"error", "cancelled"}:
            raise HTTPException(status_code=409, detail="Only failed or cancelled jobs can be retried")
        active_jobs = sum(job.status in {"queued", "downloading"} for job in jobs.values())
        if active_jobs >= 3:
            raise HTTPException(status_code=409, detail="Download worker pool is full (3 active jobs)")
        retry_id = f"job-{len(jobs) + 1}"
        retry_job = DownloadJob(retry_id, previous.request)
        jobs[retry_id] = retry_job
        storage.enqueue(previous.request.url, previous.request.url)
        executor.submit(run_download, retry_job, previous.request)
        return DownloadResponse(job_id=retry_id, status="queued")

    @app.post(f"/api/{API_VERSION}/downloads/{{job_id}}/cancel")
    async def cancel_download(job_id: str) -> dict[str, str]:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Download job not found")
        job.cancel.set()
        return {"job_id": job_id, "status": "cancelling"}

    @app.post(f"/api/{API_VERSION}/downloads/{{job_id}}/pause")
    async def pause_download(job_id: str) -> dict[str, str]:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Download job not found")
        job.pause.set()
        return {"job_id": job_id, "status": "pausing"}

    @app.post(f"/api/{API_VERSION}/downloads/{{job_id}}/resume")
    async def resume_download(job_id: str) -> dict[str, str]:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Download job not found")
        job.pause.clear()
        job.status = "downloading"
        events.publish({"job_id": job_id, "status": "resuming"})
        return {"job_id": job_id, "status": "resuming"}

    @app.websocket("/ws")
    async def websocket(websocket: WebSocket) -> None:
        expected = os.getenv("VIDFLOW_SIDECAR_TOKEN")
        if expected and websocket.query_params.get("token") != expected:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        queue = await events.connect()
        try:
            while True:
                await websocket.send_json(await queue.get())
        except WebSocketDisconnect:
            events.disconnect(queue)

    @app.post(f"/api/{API_VERSION}/phase7/chapter-ranges", response_model=ChapterRangeResponse)
    async def phase7_chapter_ranges(request: ChapterRangeRequest) -> ChapterRangeResponse:
        return ChapterRangeResponse(ranges=chapter_ranges(request.chapters))

    @app.post(f"/api/{API_VERSION}/phase7/import-list", response_model=ImportListResponse)
    async def phase7_import_list(request: ImportListRequest) -> ImportListResponse:
        return parse_import_list(request.content)

    @app.get(f"/api/{API_VERSION}/phase7/subscriptions", response_model=list[Subscription])
    async def list_subscriptions() -> list[Subscription]:
        return list(phase7a.subscriptions.values())

    @app.post(f"/api/{API_VERSION}/phase7/subscriptions", response_model=Subscription)
    async def add_subscription(request: SubscriptionCreate) -> Subscription:
        subscription = Subscription(**request.model_dump())
        phase7a.subscriptions[subscription.id] = subscription
        return subscription

    @app.post(f"/api/{API_VERSION}/phase7/subscriptions/{{subscription_id}}/pause", response_model=Subscription)
    async def pause_subscription(subscription_id: str) -> Subscription:
        subscription = phase7a.subscriptions.get(subscription_id)
        if subscription is None:
            raise HTTPException(status_code=404, detail="Subscription not found")
        subscription.paused = not subscription.paused
        return subscription

    @app.post(f"/api/{API_VERSION}/phase7/subscriptions/{{subscription_id}}/check", response_model=list[str])
    async def check_subscription(subscription_id: str) -> list[str]:
        subscription = phase7a.subscriptions.get(subscription_id)
        if subscription is None:
            raise HTTPException(status_code=404, detail="Subscription not found")
        if subscription.paused:
            return []
        entries = extract_flat_entries(subscription.url)
        new_ids = new_subscription_ids(subscription.last_video_id, entries)
        if entries:
            subscription.last_video_id = str(entries[0].get("id")) if entries[0].get("id") else subscription.last_video_id
        subscription.last_checked_at = datetime.now(timezone.utc)
        return new_ids

    @app.post(f"/api/{API_VERSION}/phase7/scheduled", response_model=ScheduledJob)
    async def schedule_download(job: ScheduledJob) -> ScheduledJob:
        phase7a.jobs[job.id] = job
        return job

    @app.post(f"/api/{API_VERSION}/phase7/promote-due", response_model=list[ScheduledJob])
    async def promote_due_downloads() -> list[ScheduledJob]:
        return phase7a.promote_due_jobs()

    return app


app = create_app()