"""The committed eval corpus, and running retrieval without HyDE."""

import importlib.util
import json
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from stepwise.indexing import indexer
from stepwise.models import TutorialDB

SCRIPTS = Path(__file__).parent.parent / "scripts"
_spec = importlib.util.spec_from_file_location("eval_corpus", SCRIPTS / "eval_corpus.py")
eval_corpus = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eval_corpus)


def test_corpus_holds_every_tutorial_the_queries_expect():
    data = json.loads((SCRIPTS / "eval_queries.json").read_text())
    expected = {v for q in data["queries"] for v in q["expected_video_ids"]}
    corpus = eval_corpus.read()  # also checks there is one image vector per step
    videos = {t.meta["video_id"] for t, _ in corpus}
    assert expected | set(data["intended_corpus_video_ids"]) <= videos
    # Tutorials outside the Stripe corpus are what make cross-corpus bleed possible.
    assert videos - set(data["intended_corpus_video_ids"])
    assert not videos & eval_corpus.EXCLUDED_VIDEO_IDS


@pytest.mark.parametrize("has_image", [True, False])
def test_image_half_undoes_fusion(has_image):
    rng = np.random.default_rng(0)
    text = rng.standard_normal(indexer.TEXT_EMB_DIM)
    image = rng.standard_normal(indexer.IMAGE_EMB_DIM) if has_image else None
    fused = indexer._fuse_embeddings(text, image)

    half = eval_corpus.image_half(fused)
    rebuilt = indexer._fuse_embeddings(text, half if half.any() else None)
    np.testing.assert_allclose(rebuilt, fused, atol=1e-6)


def test_load_refuses_a_database_with_tutorials():
    with indexer.get_db_session() as s:
        s.add(TutorialDB(id=str(uuid.uuid4()), source_url="https://youtu.be/x"))
        s.commit()
    with pytest.raises(SystemExit, match="already has tutorials"):
        eval_corpus.load()


@pytest.mark.parametrize("use_hyde, embedded", [(True, "a hypothetical step"), (False, "how?")])
def test_lookup_only_calls_claude_with_hyde(use_hyde, embedded):
    from stepwise.retrieval import retriever

    text_model = MagicMock()
    text_model.encode.return_value = np.ones(indexer.TEXT_EMB_DIM, dtype=np.float32)
    with (
        patch.object(
            retriever, "_hypothetical_step", return_value=("a hypothetical step", None)
        ) as hyde,
        patch.object(retriever, "_get_text_model", return_value=text_model),
    ):
        retriever._lookup("how?", f"empty-{uuid.uuid4().hex[:8]}", None, 5, [], use_hyde=use_hyde)
    assert hyde.called is use_hyde
    assert text_model.encode.call_args.args[0] == embedded
