"""GET /eval/runs and GET /eval/runs/{id}."""

import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from stepwise.indexing.indexer import get_db_session
from stepwise.models import EvalCaseResultDB, EvalRunDB, LibraryDB


@pytest.fixture
def library():
    """A library of its own, so runs saved by other tests don't show up."""
    lib = f"lib-{uuid.uuid4().hex[:8]}"
    with get_db_session() as s:
        s.add(LibraryDB(id=lib, name=lib))
        s.commit()
    return lib


def _add_run(library: str, started: datetime) -> str:
    run_id = str(uuid.uuid4())
    with get_db_session() as s:
        s.add(EvalRunDB(
            id=run_id, library_id=library, created_at=started,
            finished_at=started + timedelta(seconds=10),
            dataset_path="scripts/eval_queries.json", dataset_sha256="a" * 64,
            git_sha="abc123", config={"top_k": 5},
            metrics={"answerable_retrieval": {"pass_rate": 70.0}},
            cases=[
                EvalCaseResultDB(case_id=cid, query=f"query {cid}", coverage="full",
                                 verdict="PASS", first_hit_rank=1, expected_video_ids=["v"],
                                 retrieved=[{"step_id": "s", "video_id": "v"}])
                for cid in ("q02", "q01")
            ],
        ))
        s.commit()
    return run_id


def test_list_is_newest_first_without_cases(app_client, library):
    start = datetime(2026, 1, 1)
    old, new = _add_run(library, start), _add_run(library, start + timedelta(days=1))

    runs = app_client.get("/eval/runs", params={"library_id": library}).json()
    assert [r["id"] for r in runs] == [new, old]
    assert runs[0]["metrics"] == {"answerable_retrieval": {"pass_rate": 70.0}}
    assert "cases" not in runs[0]

    limited = app_client.get("/eval/runs", params={"library_id": library, "limit": 1}).json()
    assert [r["id"] for r in limited] == [new]


def test_list_is_scoped_to_the_library(app_client, library):
    run_id = _add_run(library, datetime(2026, 1, 1))
    default = app_client.get("/eval/runs", params={"limit": 200}).json()
    assert run_id not in {r["id"] for r in default}


def test_detail_returns_every_case_in_id_order(app_client, library):
    run_id = _add_run(library, datetime(2026, 1, 1))
    run = app_client.get(f"/eval/runs/{run_id}").json()
    assert (run["id"], run["git_sha"], run["dataset_sha256"]) == (run_id, "abc123", "a" * 64)
    assert [c["case_id"] for c in run["cases"]] == ["q01", "q02"]
    assert run["cases"][0] == {
        "case_id": "q01", "query": "query q01", "coverage": "full", "verdict": "PASS",
        "first_hit_rank": 1, "expected_video_ids": ["v"],
        "retrieved": [{"step_id": "s", "video_id": "v"}], "error": None,
    }


def test_unknown_run_is_404(app_client):
    assert app_client.get("/eval/runs/nope").status_code == 404


@pytest.mark.parametrize("path", ["/eval/runs", "/eval/runs/nope"])
def test_requires_the_api_key_when_one_is_set(app_client, path):
    # The middleware's own reference: test_config reloads stepwise.config.
    with patch("stepwise.api.middleware.settings.api_key", "secret"):
        assert app_client.get(path).status_code == 401
