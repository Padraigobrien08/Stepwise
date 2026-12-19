"""The one-off Chroma -> pgvector copy script, against a real Chroma client."""

import importlib
import importlib.util
import sys
import uuid
from pathlib import Path

import numpy as np
import pytest

import stepwise.config
from stepwise.indexing.indexer import FUSED_EMB_DIM, get_db_session
from stepwise.models import StepDB, TutorialDB

REPO = Path(__file__).parent.parent
_spec = importlib.util.spec_from_file_location(
    "chroma_to_pgvector", REPO / "scripts" / "chroma_to_pgvector.py"
)
chroma_to_pgvector = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(chroma_to_pgvector)


@pytest.fixture
def chroma(tmp_path):
    """A real Chroma client; conftest replaces the chromadb module with a mock."""
    saved = sys.modules.pop("chromadb", None)
    yield importlib.import_module("chromadb").PersistentClient(path=str(tmp_path / "chroma"))
    if saved is not None:
        sys.modules["chromadb"] = saved


def _vec(seed: int) -> list[float]:
    v = np.random.default_rng(seed).standard_normal(FUSED_EMB_DIM).astype(np.float32)
    return (v / np.linalg.norm(v)).tolist()


def _stored(v) -> np.ndarray:
    # vector stores float32; pgvector's reader returns float64, so compare as float32.
    return np.asarray(v, dtype=np.float32)


def test_copies_vectors_exactly_and_only_into_empty_columns(chroma):
    tid = f"tut-{uuid.uuid4().hex[:8]}"
    new, already, orphan = f"{tid}-1", f"{tid}-2", f"{tid}-gone"
    with get_db_session() as s:
        s.add(TutorialDB(id=tid, source_url=f"https://youtu.be/{tid}"))
        s.add(StepDB(id=new, tutorial_id=tid, step_number=1))
        # Indexed since the upgrade: its vector is newer than Chroma's and must stay.
        s.add(StepDB(id=already, tutorial_id=tid, step_number=2, embedding=_vec(99)))
        s.commit()
    chroma.create_collection("steps").add(
        ids=[new, already, orphan], embeddings=[_vec(1), _vec(2), _vec(3)]
    )
    chroma.create_collection("tutorial_centroids").add(ids=[tid], embeddings=[_vec(4)])

    url = stepwise.config.settings.database_url
    report = chroma_to_pgvector.copy(chroma, url)

    assert report["steps"]["in_chroma"] == 3 and report["steps"]["no_matching_row"] == 1
    assert report["steps"]["copied"] == 1 and report["tutorials"]["copied"] == 1
    with get_db_session() as s:
        same = np.testing.assert_array_equal
        same(_stored(s.get(StepDB, new).embedding), _stored(_vec(1)))
        same(_stored(s.get(StepDB, already).embedding), _stored(_vec(99)))
        same(_stored(s.get(TutorialDB, tid).centroid), _stored(_vec(4)))

    again = chroma_to_pgvector.copy(chroma, url)
    assert again["steps"]["copied"] == 0 and again["tutorials"]["copied"] == 0
