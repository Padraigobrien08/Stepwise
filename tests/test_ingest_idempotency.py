"""Tests for ingest idempotency — no duplicate jobs for existing source URLs."""

from unittest.mock import MagicMock, patch

import pytest


class _FakeSessionCtx:
    def __init__(self, session):
        self._session = session

    def __enter__(self):
        return self._session

    def __exit__(self, *_args):
        return False


def _mock_session_with_existing(existing=None):
    session = MagicMock()
    query = session.query.return_value
    filter_by = query.filter_by.return_value
    filter_by.first.return_value = existing
    return session


class TestIngestIdempotency:
    def test_existing_canonical_url_returns_tutorial_without_job(self, app_client):
        existing = MagicMock()
        existing.id = "tut-existing"
        existing.steps = [1, 2, 3]

        session = _mock_session_with_existing(existing)

        with patch(
            "stepwise.api.app.get_db_session",
            side_effect=lambda: _FakeSessionCtx(session),
        ):
            resp = app_client.post(
                "/ingest",
                json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
            )

        assert resp.status_code == 202
        data = resp.json()
        assert data["existing"] is True
        assert data["tutorial_id"] == "tut-existing"
        assert data["step_count"] == 3
        assert "job_id" not in data

    def test_youtu_be_url_normalized_before_lookup(self, app_client):
        existing = MagicMock()
        existing.id = "tut-short"
        existing.steps = []

        session = _mock_session_with_existing(existing)

        with patch(
            "stepwise.api.app.get_db_session",
            side_effect=lambda: _FakeSessionCtx(session),
        ):
            resp = app_client.post(
                "/ingest",
                json={"url": "https://youtu.be/dQw4w9WgXcQ"},
            )

        assert resp.json()["existing"] is True
        session.query.return_value.filter_by.assert_called_with(
            source_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            library_id="local",
        )

    def test_new_url_queues_background_job(self, app_client):
        session = MagicMock()
        query = session.query.return_value
        query.filter_by.return_value.first.return_value = None

        with patch(
            "stepwise.api.app.get_db_session",
            side_effect=lambda: _FakeSessionCtx(session),
        ), patch("stepwise.api.app.run_youtube_ingestion"):
            resp = app_client.post(
                "/ingest",
                json={"url": "https://www.youtube.com/watch?v=brand_new_id"},
            )

        assert resp.status_code == 202
        data = resp.json()
        assert "job_id" in data
        assert data.get("existing") is not True
        assert session.add.called

    def test_notion_ingest_existing_page_skips_job(self, app_client):
        existing = MagicMock()
        existing.id = "notion-tut"
        existing.steps = [1]

        session = _mock_session_with_existing(existing)

        with patch(
            "stepwise.api.app.get_db_session",
            side_effect=lambda: _FakeSessionCtx(session),
        ):
            resp = app_client.post(
                "/ingest/notion",
                json={
                    "page_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    "notion_token": "secret_test",
                },
            )

        data = resp.json()
        assert data["existing"] is True
        assert data["tutorial_id"] == "notion-tut"


@pytest.mark.parametrize("url", ["https://vimeo.com/123456789", "not a url"])
def test_non_youtube_url_is_rejected_before_queueing(app_client, url):
    with patch("stepwise.api.app.run_youtube_ingestion") as task:
        resp = app_client.post("/ingest", json={"url": url})
    assert resp.status_code == 422
    task.assert_not_called()


def test_rejection_detail_is_a_displayable_string(app_client):
    # The web ingest modal shows `data.detail` as the error message.
    resp = app_client.post("/ingest", json={"url": "https://vimeo.com/123456789"})
    assert resp.json() == {"detail": "Not a YouTube video URL"}


def test_short_link_then_full_url_is_one_tutorial(app_client):
    """Round trip: store the tutorial under the URL the ingestion task is given,
    as the pipeline does, then resubmit the same video in another URL form."""
    import uuid

    from stepwise.indexing.indexer import get_db_session
    from stepwise.models import TutorialDB

    video_id = uuid.uuid4().hex[:11]
    with patch("stepwise.api.app.run_youtube_ingestion") as task:
        first = app_client.post("/ingest", json={"url": f"https://youtu.be/{video_id}"})
    assert "job_id" in first.json()
    job_id, task_url = task.call_args.args[:2]

    with get_db_session() as session:
        session.add(TutorialDB(id=f"tut-{video_id}", source_url=task_url, title="t"))
        session.commit()

    with patch("stepwise.api.app.run_youtube_ingestion") as task:
        second = app_client.post(
            "/ingest", json={"url": f"https://www.youtube.com/watch?v={video_id}&t=10s"}
        )
    assert second.json() == {"tutorial_id": f"tut-{video_id}", "step_count": 0, "existing": True}
    task.assert_not_called()
