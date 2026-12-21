"""
Ingest-time duplicate detection.

After a tutorial is indexed, _check_tutorial_overlap() samples its step
embeddings, finds nearest neighbours from other tutorials, and flags the
tutorial in its meta if it substantially overlaps an existing one.

This runs as a background task so it never blocks the ingest response.
"""
import logging
import random

from sqlalchemy import select

from stepwise.indexing.indexer import get_db_session
from stepwise.models import StepDB, TutorialDB

log = logging.getLogger(__name__)

# Step-level distance (squared L2 over the whole vector) below which two steps are
# considered near-duplicates. Empirically: identical steps land ~0.0–0.1; paraphrases ~0.2–0.4.
_STEP_DUP_DISTANCE = 0.4

# If this fraction of sampled steps have a near-duplicate in another tutorial,
# flag that tutorial as a potential duplicate.
_OVERLAP_THRESHOLD = 0.5

# Max steps to sample per tutorial (keep the check fast).
_SAMPLE_SIZE = 20


def check_tutorial_overlap(tutorial_id: str, library_id: str) -> None:
    """
    Background task: compare the new tutorial's steps against the existing index
    within the same library. Writes `meta.potential_duplicate_of = <other_tutorial_id>`
    if significant overlap is detected. Safe to call multiple times — idempotent.
    """
    try:
        with get_db_session() as session:
            own = session.execute(
                select(StepDB.id, StepDB.embedding).where(
                    StepDB.tutorial_id == tutorial_id, StepDB.embedding.isnot(None)
                )
            ).all()
        if not own:
            return

        step_ids = [step_id for step_id, _ in own]
        embeddings = [emb for _, emb in own]

        # Sample for efficiency on large tutorials
        n = min(_SAMPLE_SIZE, len(step_ids))
        indices = random.sample(range(len(step_ids)), n)
        sample_embs = [embeddings[i] for i in indices]
        sample_ids = {step_ids[i] for i in indices}

        overlap: dict[str, int] = {}
        for emb in sample_embs:
            dist = StepDB.embedding.l2_distance(emb)
            with get_db_session() as session:
                neighbors = session.execute(
                    select(StepDB.id, StepDB.tutorial_id, dist)
                    .where(StepDB.library_id == library_id, StepDB.embedding.isnot(None))
                    .order_by(dist)
                    .limit(3)
                ).all()
            for other_step_id, other_tid, d in neighbors:
                # Skip self-hits and steps we sampled
                if (
                    not other_tid
                    or other_tid == tutorial_id
                    or other_step_id in sample_ids
                ):
                    continue
                if d ** 2 <= _STEP_DUP_DISTANCE:
                    overlap[other_tid] = overlap.get(other_tid, 0) + 1

        flagged = None
        for other_tid, count in overlap.items():
            if count / n >= _OVERLAP_THRESHOLD:
                flagged = other_tid
                break

        with get_db_session() as session:
            t = session.get(TutorialDB, tutorial_id)
            if t:
                m = dict(t.meta or {})
                if flagged:
                    m["potential_duplicate_of"] = flagged
                    log.warning(
                        "Tutorial %s flagged as potential duplicate of %s "
                        "(%.0f%% step overlap)",
                        tutorial_id,
                        flagged,
                        (overlap[flagged] / n) * 100,
                    )
                else:
                    m.pop("potential_duplicate_of", None)
                t.meta = m
                session.commit()

    except Exception:
        log.exception("Overlap check failed for tutorial %s", tutorial_id)
