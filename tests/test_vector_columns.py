"""The pgvector columns added in migration 0002."""

import uuid

import numpy as np
import pytest

from stepwise.indexing.indexer import (
    FUSED_EMB_DIM,
    IMAGE_EMB_DIM,
    TEXT_EMB_DIM,
    _fuse_embeddings,
    get_db_session,
)
from stepwise.models import StepDB, TutorialDB


def test_column_dimension_matches_the_indexer():
    # The model hard-codes 896 to avoid importing the indexer; this keeps them in step.
    assert StepDB.__table__.c.embedding.type.dim == FUSED_EMB_DIM
    assert TutorialDB.__table__.c.centroid.type.dim == FUSED_EMB_DIM


def test_embedding_and_centroid_round_trip():
    vec = np.random.default_rng(0).standard_normal(FUSED_EMB_DIM).astype(np.float32)
    tid = f"tut-{uuid.uuid4().hex[:8]}"
    with get_db_session() as s:
        s.add(TutorialDB(id=tid, source_url=f"https://youtu.be/{tid}", centroid=vec))
        s.add(StepDB(id=f"{tid}-1", tutorial_id=tid, step_number=1, embedding=vec))
        s.commit()
    with get_db_session() as s:
        step = s.get(StepDB, f"{tid}-1")
        np.testing.assert_allclose(step.embedding, vec)
        np.testing.assert_allclose(s.get(TutorialDB, tid).centroid, vec)


def _tutorial(n_steps=2):
    from stepwise.models import Step, Tutorial

    tid = f"tut-{uuid.uuid4().hex[:8]}"
    steps = [
        Step(id=f"{tid}-{i}", tutorial_id=tid, step_number=i, title=f"T{i}", description="d")
        for i in range(1, n_steps + 1)
    ]
    return Tutorial(id=tid, source_url=f"https://youtu.be/{tid}", title="t", steps=steps)


def _text_model(n_steps):
    from unittest.mock import MagicMock

    from stepwise.indexing.indexer import TEXT_EMB_DIM

    model = MagicMock()
    rng = np.random.default_rng(1)
    model.encode.return_value = rng.standard_normal((n_steps, TEXT_EMB_DIM)).astype(np.float32)
    return model


def test_index_tutorial_stores_step_vectors_and_centroid():
    from unittest.mock import MagicMock, patch

    from stepwise.indexing import indexer

    tutorial = _tutorial()
    with (
        patch.object(indexer, "_get_text_model", return_value=_text_model(2)),
        patch.object(indexer, "_get_clip_model", return_value=MagicMock()),
    ):
        indexer.index_tutorial(tutorial)
        expected = indexer._embed_steps(tutorial.steps)

    with get_db_session() as s:
        for step, vec in zip(tutorial.steps, expected, strict=True):
            np.testing.assert_allclose(s.get(StepDB, step.id).embedding, vec, rtol=1e-6)
        np.testing.assert_allclose(s.get(TutorialDB, tutorial.id).centroid,
                                   indexer._centroid(expected), rtol=1e-6)


def test_embedding_failure_writes_nothing():
    # Before this change the rows were committed first, leaving a tutorial that
    # dedupe treats as existing but that search can never return.
    from unittest.mock import MagicMock, patch

    import pytest

    from stepwise.indexing import indexer

    tutorial = _tutorial()
    broken = MagicMock()
    broken.encode.side_effect = RuntimeError("encoder failed")
    with (
        patch.object(indexer, "_get_text_model", return_value=broken),
        pytest.raises(RuntimeError),
    ):
        indexer.index_tutorial(tutorial)

    with get_db_session() as s:
        assert s.get(TutorialDB, tutorial.id) is None


def test_reindex_fills_embeddings_and_keeps_the_rest_of_the_row():
    # A tutorial indexed before migration 0002: rows exist, vectors don't.
    from unittest.mock import MagicMock, patch

    from stepwise.api import app as app_module
    from stepwise.indexing import indexer

    tid = f"tut-{uuid.uuid4().hex[:8]}"
    with get_db_session() as s:
        s.add(TutorialDB(id=tid, source_url=f"https://youtu.be/{tid}", title="t",
                         meta={"duration": 60}))
        for i in (1, 2):
            s.add(StepDB(id=f"{tid}-{i}", tutorial_id=tid, step_number=i, title=f"T{i}",
                         description="d", action_type="click", timestamp_start=float(i),
                         timestamp_end=i + 0.5, transcript_source="said", confidence_score=0.7))
        s.commit()

    with (
        patch.object(indexer, "_get_text_model", return_value=MagicMock(
            encode=lambda texts, **_: np.ones((len(texts), 384), dtype=np.float32))),
        patch.object(indexer, "_get_clip_model", return_value=MagicMock()),
    ):
        app_module._run_reindex()

    with get_db_session() as s:
        steps = s.query(StepDB).filter_by(tutorial_id=tid).all()
        assert len(steps) == 2 and all(st.embedding is not None for st in steps)
        t = s.get(TutorialDB, tid)
        assert t.centroid is not None and t.meta == {"duration": 60}
        step = s.get(StepDB, f"{tid}-2")
        assert (step.action_type, step.timestamp_start, step.timestamp_end,
                step.transcript_source, step.confidence_score) == ("click", 2.0, 2.5, "said", 0.7)


def _library_with(tutorials: dict[str, list[list[float]]]) -> str:
    """A fresh library holding the given tutorials, each a list of step vectors."""
    from stepwise.models import LibraryDB

    lib = f"lib-{uuid.uuid4().hex[:8]}"
    with get_db_session() as s:
        s.add(LibraryDB(id=lib, name=lib))
        for name, vecs in tutorials.items():
            tid = f"{lib}-{name}"
            s.add(TutorialDB(id=tid, library_id=lib, source_url=f"https://y/{tid}"))
            for n, v in enumerate(vecs, 1):
                s.add(StepDB(id=f"{tid}-{n}", library_id=lib, tutorial_id=tid,
                             step_number=n, title="t", description="d", embedding=v))
        s.commit()
    return lib


def _axis(i: int) -> list[float]:
    v = np.zeros(FUSED_EMB_DIM, dtype=np.float32)
    v[i] = 1.0
    return v.tolist()


def test_search_distances_are_squared_l2():
    # The unit the thresholds are in. Orthogonal unit vectors: 2.0 (plain L2 would be
    # ~1.414, cosine distance 1.0).
    from stepwise.retrieval.retriever import _search_steps

    lib = _library_with({"a": [_axis(0), _axis(1)]})
    _docs, metas, distances = _search_steps(_axis(0)[:TEXT_EMB_DIM], lib, None)

    assert [m["step_number"] for m in metas] == [1, 2]
    assert distances == pytest.approx([0.0, 2.0])


def test_a_screenshot_does_not_change_a_steps_distance():
    # A query has no image, so an image half in the comparison made every step with
    # a screenshot look further away than the same step without one.
    from stepwise.retrieval.retriever import _search_steps

    text = np.array(_axis(0)[:TEXT_EMB_DIM])
    query = (text + np.array(_axis(1)[:TEXT_EMB_DIM])).tolist()  # cos 0.707 to the step
    image = np.ones(IMAGE_EMB_DIM)
    lib = _library_with({"a": [_fuse_embeddings(text, None).tolist(),
                               _fuse_embeddings(text, image).tolist()]})
    _docs, _metas, distances = _search_steps(query, lib, None)

    assert distances == pytest.approx([2 - 2 ** 0.5] * 2)


def test_overlap_check_flags_a_duplicate_tutorial_and_not_a_distinct_one():
    from stepwise.indexing.dedup import check_tutorial_overlap

    lib = _library_with({
        "orig": [_axis(0), _axis(1)],
        "copy": [_axis(0), _axis(1)],   # same steps as orig
        "other": [_axis(5), _axis(6)],  # unrelated
    })
    check_tutorial_overlap(f"{lib}-copy", lib)
    check_tutorial_overlap(f"{lib}-other", lib)

    with get_db_session() as s:
        assert s.get(TutorialDB, f"{lib}-copy").meta["potential_duplicate_of"] == f"{lib}-orig"
        assert "potential_duplicate_of" not in (s.get(TutorialDB, f"{lib}-other").meta or {})
