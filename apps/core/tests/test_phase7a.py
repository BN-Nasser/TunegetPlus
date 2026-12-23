from datetime import datetime, timedelta, timezone

from app.phase7a import Phase7AStore, chapter_ranges, parse_import_list


def test_chapter_ranges_drop_invalid_ranges() -> None:
    assert chapter_ranges([(0, 10), (12.5, 30), (5, 5), (-1, 2)]) == [
        {"start_time": 0.0, "end_time": 10.0},
        {"start_time": 12.5, "end_time": 30.0},
    ]


def test_import_list_ignores_comments_and_reports_invalid_lines() -> None:
    result = parse_import_list("# saved\nhttps://example.test/a\nnot-a-url\n\nhttp://example.test/b")
    assert result.total == 3
    assert result.queued == 2
    assert result.invalid == 1
    assert result.results[1].status == "invalid"


def test_scheduled_jobs_promote_at_due_time() -> None:
    store = Phase7AStore()
    job = store.jobs.setdefault(
        "job-1",
        __import__("app.phase7a", fromlist=["ScheduledJob"]).ScheduledJob(
            id="job-1",
            url="https://example.test/video",
            scheduled_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ),
    )
    assert store.promote_due_jobs(datetime.now(timezone.utc)) == [job]
    assert job.state == "queued"
