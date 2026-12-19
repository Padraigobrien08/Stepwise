"""The pgvector columns added in migration 0002."""

import uuid

import numpy as np

from stepwise.indexing.indexer import FUSED_EMB_DIM, get_db_session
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
