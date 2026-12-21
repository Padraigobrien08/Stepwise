from pathlib import Path

import numpy as np
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from stepwise.config import settings
from stepwise.ml.registry import get_clip_encoder, get_text_encoder
from stepwise.models import StepDB, Tutorial, TutorialDB, get_engine

# Embedding dimensions — must stay in sync with the models below.
TEXT_EMB_DIM = 384   # all-MiniLM-L6-v2
IMAGE_EMB_DIM = 512  # clip-ViT-B-32 (index-time screenshot encoding only)
FUSED_EMB_DIM = TEXT_EMB_DIM + IMAGE_EMB_DIM

_engine = None


def _get_engine():
    global _engine
    if _engine is None:
        _engine = get_engine(settings.database_url)
    return _engine


def get_db_session() -> Session:
    return Session(_get_engine())


def _get_text_model():
    return get_text_encoder()


def _get_clip_model():
    return get_clip_encoder()


def _fuse_embeddings(text_emb: np.ndarray, image_emb: np.ndarray | None) -> np.ndarray:
    """Concatenate normalised text + image embeddings, then normalise the result.

    Index time: steps with screenshots pass a CLIP image embedding; steps without
    use a zero image half. Query time: always pass image_emb=None (see
    retriever._make_query_embedding) for text-first retrieval.

    Final normalisation ensures consistent unit-norm vectors across the whole
    collection regardless of whether a step has an image. This makes L2 distance
    equivalent to cosine distance and the MAX_DISTANCE threshold reliable.
    """
    t = text_emb / np.linalg.norm(text_emb)
    i = (
        np.zeros(IMAGE_EMB_DIM, dtype=np.float32)
        if image_emb is None
        else image_emb / np.linalg.norm(image_emb)
    )
    fused = np.concatenate([t, i])
    return fused / np.linalg.norm(fused)


def index_tutorial(tutorial: Tutorial) -> None:
    """Persist a tutorial, its steps and their embeddings.

    Embeddings are computed before anything is written, and rows and vectors are
    committed together, so a failure leaves no tutorial that exists but can't be
    searched.
    """
    embeddings = _embed_steps(tutorial.steps)
    centroid = _centroid(embeddings) if embeddings else None
    _index_relational(tutorial, embeddings, centroid)


def _embed_steps(steps: list) -> list[list[float]]:
    if not steps:
        return []
    texts = [f"{s.title}. {s.description}" for s in steps]
    text_embeddings = _get_text_model().encode(texts, convert_to_numpy=True)

    clip_model = _get_clip_model()
    fused_embeddings = []
    for step, text_emb in zip(steps, text_embeddings):
        image_emb = None
        if step.visual_reference and Path(step.visual_reference).exists():
            img = Image.open(step.visual_reference).convert("RGB")
            image_emb = clip_model.encode(img, convert_to_numpy=True)
        fused_embeddings.append(_fuse_embeddings(text_emb, image_emb).tolist())
    return fused_embeddings


def _centroid(embeddings: list[list[float]]) -> list[float]:
    """Mean of the step embeddings, re-normalised to unit length."""
    centroid = np.mean(embeddings, axis=0)
    return (centroid / np.linalg.norm(centroid)).tolist()


def _index_relational(
    tutorial: Tutorial, embeddings: list[list[float]], centroid: list[float] | None
) -> None:
    with get_db_session() as session:
        session.merge(TutorialDB(
            id=tutorial.id,
            library_id=tutorial.library_id,
            source_url=tutorial.source_url,
            title=tutorial.title,
            source_type=tutorial.source_type,
            meta=tutorial.meta,
            centroid=centroid,
        ))

        for step, embedding in zip(tutorial.steps, embeddings, strict=True):
            session.merge(StepDB(
                id=step.id,
                library_id=tutorial.library_id,
                tutorial_id=step.tutorial_id,
                step_number=step.step_number,
                title=step.title,
                description=step.description,
                action_type=step.action_type,
                visual_reference=step.visual_reference,
                timestamp_start=step.timestamp_start,
                timestamp_end=step.timestamp_end,
                transcript_source=step.transcript_source,
                confidence_score=step.confidence_score,
                embedding=embedding,
            ))

        session.commit()


def check_vector_consistency() -> dict:
    """Report steps that search can't find and centroids with nothing behind them.

    Buckets:
      - ``tutorials_missing_vectors``: tutorials with steps that have no embedding.
      - ``stale_centroids``: tutorials with a centroid but no step embeddings.
    """
    with get_db_session() as session:
        missing = session.execute(
            select(StepDB.tutorial_id, StepDB.id)
            .where(StepDB.embedding.is_(None))
            .order_by(StepDB.tutorial_id, StepDB.step_number)
        ).all()
        has_vectors = select(StepDB.id).where(
            StepDB.tutorial_id == TutorialDB.id, StepDB.embedding.isnot(None)
        ).exists()
        stale_centroids = list(session.scalars(
            select(TutorialDB.id)
            .where(TutorialDB.centroid.isnot(None), ~has_vectors)
            .order_by(TutorialDB.id)
        ))

    by_tutorial: dict[str, list[str]] = {}
    for tutorial_id, step_id in missing:
        by_tutorial.setdefault(tutorial_id, []).append(step_id)
    tutorials_missing_vectors = [
        {"tutorial_id": tid, "missing_step_ids": ids} for tid, ids in by_tutorial.items()
    ]

    return {
        "ok": not (tutorials_missing_vectors or stale_centroids),
        "tutorials_missing_vectors": tutorials_missing_vectors,
        "stale_centroids": stale_centroids,
    }
