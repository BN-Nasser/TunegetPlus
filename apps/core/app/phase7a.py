from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class ChapterRangeRequest(BaseModel):
    chapters: list[tuple[float, float]] = Field(default_factory=list)


class ChapterRangeResponse(BaseModel):
    ranges: list[dict[str, float]]


class ImportListRequest(BaseModel):
    content: str


class ImportLineResult(BaseModel):
    line: int
    url: str | None = None
    status: Literal["queued", "invalid"]
    message: str | None = None


class ImportListResponse(BaseModel):
    total: int
    queued: int
    invalid: int
    results: list[ImportLineResult]


class SubscriptionCreate(BaseModel):
    url: str
    check_interval: int = Field(default=3600, ge=60)
    download_profile_id: str | None = None

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith(("http://", "https://")):
            raise ValueError("Subscription URL must use http:// or https://")
        return value


class Subscription(SubscriptionCreate):
    id: str = Field(default_factory=lambda: str(uuid4()))
    last_checked_at: datetime | None = None
    last_video_id: str | None = None
    paused: bool = False


class ScheduledJob(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    url: str
    scheduled_at: datetime
    bandwidth_limit_kbps: int | None = Field(default=None, ge=1)
    state: Literal["scheduled", "queued"] = "scheduled"


def chapter_ranges(chapters: list[tuple[float, float]]) -> list[dict[str, float]]:
    return [{"start_time": float(start), "end_time": float(end)} for start, end in chapters if end > start and start >= 0]


def parse_import_list(content: str) -> ImportListResponse:
    results: list[ImportLineResult] = []
    for line_number, raw_line in enumerate(content.splitlines(), start=1):
        value = raw_line.strip()
        if not value or value.startswith("#"):
            continue
        if value.startswith(("http://", "https://")):
            results.append(ImportLineResult(line=line_number, url=value, status="queued"))
        else:
            results.append(ImportLineResult(line=line_number, status="invalid", message="Expected an http:// or https:// URL"))
    queued = sum(result.status == "queued" for result in results)
    return ImportListResponse(total=len(results), queued=queued, invalid=len(results) - queued, results=results)


class Phase7AStore:
    def __init__(self) -> None:
        self.subscriptions: dict[str, Subscription] = {}
        self.jobs: dict[str, ScheduledJob] = {}

    def promote_due_jobs(self, now: datetime | None = None) -> list[ScheduledJob]:
        current = now or datetime.now(timezone.utc)
        promoted: list[ScheduledJob] = []
        for job in self.jobs.values():
            scheduled = job.scheduled_at
            if scheduled.tzinfo is None:
                scheduled = scheduled.replace(tzinfo=timezone.utc)
            if job.state == "scheduled" and scheduled <= current:
                job.state = "queued"
                promoted.append(job)
        return promoted
