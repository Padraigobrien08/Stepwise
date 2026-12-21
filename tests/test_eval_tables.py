"""eval_runs / eval_case_results: what the schema guarantees on its own."""

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from stepwise.indexing.indexer import get_db_session
from stepwise.models import EvalCaseResultDB, EvalRunDB


def _run(**cases) -> EvalRunDB:
    now = datetime.now(timezone.utc)
    return EvalRunDB(
        id=f"run-{uuid.uuid4().hex[:8]}",
        created_at=now,
        finished_at=now,
        dataset_path="scripts/eval_queries.json",
        dataset_sha256="0" * 64,
        config={"top_k": 5, "transport": "in-process"},
        metrics={"answerable_retrieval": {"pass_rate": 70.0}},
        cases=[
            EvalCaseResultDB(case_id=cid, query=f"query {cid}", coverage="full",
                             verdict=verdict, first_hit_rank=1 if verdict == "PASS" else None,
                             expected_video_ids=["vid"], retrieved=[])
            for cid, verdict in cases.items()
        ],
    )


def test_run_and_cases_round_trip():
    run = _run(q01="PASS", q02="MISS")
    with get_db_session() as s:
        s.add(run)
        s.commit()
        run_id = run.id

    with get_db_session() as s:
        stored = s.get(EvalRunDB, run_id)
        assert stored.library_id == "local"
        assert stored.metrics == {"answerable_retrieval": {"pass_rate": 70.0}}
        by_case = {c.case_id: c for c in stored.cases}
        assert (by_case["q01"].verdict, by_case["q01"].first_hit_rank) == ("PASS", 1)
        assert (by_case["q02"].verdict, by_case["q02"].first_hit_rank) == ("MISS", None)


def test_deleting_a_run_deletes_its_cases_in_the_database():
    # ON DELETE CASCADE, not only the ORM cascade: a raw DELETE must not orphan cases.
    from sqlalchemy import text

    run = _run(q01="PASS")
    with get_db_session() as s:
        s.add(run)
        s.commit()
        run_id = run.id
        s.execute(text("DELETE FROM eval_runs WHERE id = :id"), {"id": run_id})
        s.commit()
        left = s.execute(text("SELECT count(*) FROM eval_case_results WHERE run_id = :id"),
                         {"id": run_id}).scalar()
    assert left == 0


def test_a_case_id_appears_once_per_run():
    run = _run(q01="PASS")
    with get_db_session() as s:
        s.add(run)
        s.commit()
        s.add(EvalCaseResultDB(run_id=run.id, case_id="q01", query="again",
                               coverage="full", verdict="MISS",
                               expected_video_ids=[], retrieved=[]))
        with pytest.raises(IntegrityError):
            s.commit()


def test_verdict_must_be_a_known_value():
    with get_db_session() as s:
        s.add(_run(q01="pass"))  # lower case: not one of the verdicts run_eval writes
        with pytest.raises(IntegrityError, match="ck_eval_case_verdict"):
            s.commit()
