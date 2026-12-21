"""Vector lifecycle: deleting a tutorial must take its vectors with it.

Vectors are columns on the tutorial and step rows, so the checks here are about
rows: what delete removes, and what the consistency report sees.
"""

import uuid

import numpy as np
import pytest

from stepwise.indexing.indexer import (
    FUSED_EMB_DIM,
    TEXT_EMB_DIM,
    check_vector_consistency,
    get_db_session,
)
from stepwise.models import StepDB, TutorialDB


def _unit(vec: np.ndarray) -> list[float]:
    return (vec / np.linalg.norm(vec)).tolist()


@pytest.fixture
def db_cleanup():
    """Track tutorial ids created in a test and remove them (+ steps) afterwards."""
    created: list[str] = []
    yield created
    with get_db_session() as session:
        for tid in created:
            t = session.get(TutorialDB, tid)
            if t:
                session.delete(t)
        session.commit()


# ── delete ──────────────────────────────────────────────────────────────────

def test_delete_removes_only_the_target_tutorials_rows(db_cleanup):
    from stepwise.api.app import _delete_tutorial_data

    keep, drop = f"keep-{uuid.uuid4()}", f"drop-{uuid.uuid4()}"
    db_cleanup.append(keep)
    _tutorial_rows(keep, [f"k-{uuid.uuid4()}" for _ in range(2)], with_vectors=True, centroid=True)
    _tutorial_rows(drop, [f"d-{uuid.uuid4()}" for _ in range(2)], with_vectors=True, centroid=True)

    _delete_tutorial_data(drop)

    with get_db_session() as session:
        assert session.get(TutorialDB, drop) is None
        assert session.query(StepDB).filter_by(tutorial_id=drop).count() == 0
        assert session.query(StepDB).filter_by(tutorial_id=keep).count() == 2


# ── prefilter behaviour after deletion ───────────────────────────────────────

def test_prefilter_excludes_deleted_tutorial():
    from stepwise.api.app import _delete_tutorial_data
    from stepwise.models import LibraryDB
    from stepwise.retrieval.retriever import _relevant_tutorial_ids

    lib, tid = f"lib-{uuid.uuid4().hex[:8]}", f"tut-{uuid.uuid4()}"
    centroid = _unit(np.ones(FUSED_EMB_DIM))
    with get_db_session() as session:
        session.add(LibraryDB(id=lib, name=lib))
        session.add(TutorialDB(id=tid, library_id=lib, source_url=f"http://x/{tid}",
                               centroid=centroid))
        session.commit()

    # A query aligned with the tutorial's centroid selects it pre-deletion.
    query = centroid[:TEXT_EMB_DIM]
    assert _relevant_tutorial_ids(query, lib, exclude_id=None) == [tid]

    _delete_tutorial_data(tid)

    # No centroids left in the library → prefilter falls back to "search all".
    assert _relevant_tutorial_ids(query, lib, exclude_id=None) is None


# ── consistency check ────────────────────────────────────────────────────────

def _tutorial_rows(tid: str, step_ids: list[str], with_vectors: bool, centroid: bool):
    vec = _unit(np.ones(FUSED_EMB_DIM))
    with get_db_session() as session:
        session.add(TutorialDB(id=tid, source_url=f"http://x/{tid}",
                               centroid=vec if centroid else None))
        for i, sid in enumerate(step_ids, 1):
            session.add(StepDB(id=sid, tutorial_id=tid, step_number=i,
                               embedding=vec if with_vectors else None))
        session.commit()


def test_consistency_clean(db_cleanup):
    tid = f"tut-{uuid.uuid4()}"
    db_cleanup.append(tid)
    _tutorial_rows(tid, [f"s-{uuid.uuid4()}" for _ in range(2)], with_vectors=True, centroid=True)

    report = check_vector_consistency()
    assert not any(t["tutorial_id"] == tid for t in report["tutorials_missing_vectors"])
    assert tid not in report["stale_centroids"]


def test_consistency_stale_centroid(db_cleanup):
    """A centroid with no step vectors behind it is reported stale."""
    tid = f"tut-{uuid.uuid4()}"
    db_cleanup.append(tid)
    _tutorial_rows(tid, [], with_vectors=False, centroid=True)

    report = check_vector_consistency()
    assert tid in report["stale_centroids"]
    assert report["ok"] is False


def test_consistency_tutorial_missing_vectors(db_cleanup):
    tid = f"tut-{uuid.uuid4()}"
    step_ids = [f"s-{uuid.uuid4()}" for _ in range(3)]
    db_cleanup.append(tid)
    _tutorial_rows(tid, step_ids, with_vectors=False, centroid=False)

    report = check_vector_consistency()
    entry = next(t for t in report["tutorials_missing_vectors"] if t["tutorial_id"] == tid)
    assert entry["missing_step_ids"] == step_ids
