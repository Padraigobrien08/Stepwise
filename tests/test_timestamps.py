"""Every datetime the API returns says it is UTC, so browsers don't read it as local time."""

import re
import uuid
from datetime import datetime, timedelta

from stepwise.indexing import get_db_session
from stepwise.models import (
    EvalRunDB,
    JobDB,
    JobEventDB,
    LibraryDB,
    QueryLogDB,
    WatcherDB,
)

ISO_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
T = datetime(2026, 12, 22, 9, 30)   # naive UTC, as the columns hold it


def _strings(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, str):
        yield value


def test_every_datetime_in_the_api_carries_its_utc_offset(app_client):
    lib = f"lib-{uuid.uuid4().hex[:8]}"
    job, run = str(uuid.uuid4()), str(uuid.uuid4())
    with get_db_session() as s:
        s.add(LibraryDB(id=lib, name=lib, created_at=T))
        s.flush()
        s.add(JobDB(id=job, library_id=lib, status="done", created_at=T, updated_at=T,
                    started_at=T, completed_at=T + timedelta(minutes=2)))
        s.flush()
        s.add(JobEventDB(job_id=job, message="done", created_at=T))
        s.add(WatcherDB(id=str(uuid.uuid4()), library_id=lib, source_type="youtube_channel",
                        source_id="UC123", label="w", created_at=T))
        s.add(QueryLogDB(id=str(uuid.uuid4()), library_id=lib, query_text="q", created_at=T))
        s.add(EvalRunDB(id=run, library_id=lib, created_at=T, finished_at=T,
                        dataset_path="d", dataset_sha256="a" * 64, config={}, metrics={}))
        s.commit()

    responses = {
        path: app_client.get(path, params={"library_id": lib, "since": "all"})
        for path in ["/libraries", "/jobs", f"/jobs/{job}", "/watchers",
                     "/admin/query-logs", "/eval/runs", f"/eval/runs/{run}"]
    }
    for path, response in responses.items():
        assert response.status_code == 200, path
        datetimes = [s for s in _strings(response.json()) if ISO_DATETIME.match(s)]
        assert datetimes, f"{path} returned no datetimes to check"
        naive = [s for s in datetimes if not s.endswith(("+00:00", "Z"))]
        assert not naive, f"{path}: {naive}"

    assert responses[f"/jobs/{job}"].json()["created_at"] == "2026-12-22T09:30:00+00:00"
