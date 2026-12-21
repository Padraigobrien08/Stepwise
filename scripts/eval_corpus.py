#!/usr/bin/env python3
"""The fixed corpus the retrieval eval runs against in CI.

    python scripts/eval_corpus.py load     # fill an empty, migrated database
    python scripts/eval_corpus.py export   # rewrite scripts/eval_corpus/ from a database

Ingesting the real videos needs Claude, Whisper and CLIP, so their output is
committed instead: step text in corpus.json, and in image_embeddings.npy one CLIP
vector per step in the same order (all zeros for a step without a screenshot).
``load`` embeds the text and fuses the two halves with the indexer's own code, so
the eval still exercises text embedding, fusion and centroids. It does not cover
ingestion or CLIP.

Both use DATABASE_URL. ``load`` refuses a database that already has tutorials.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from stepwise.indexing import get_db_session, indexer
from stepwise.models import Step, Tutorial, TutorialDB

CORPUS_DIR = Path(__file__).parent / "eval_corpus"
# Teaches evading Stripe's fraud checks, so it must not be committed or recommended.
EXCLUDED_VIDEO_IDS = {"ArD4oZDtL_0"}
STEP_FIELDS = ("id", "step_number", "title", "description", "timestamp_start", "timestamp_end")


def image_half(embedding) -> np.ndarray:
    """The unit CLIP vector inside a fused embedding, or zeros if it had no image."""
    half = np.asarray(embedding, dtype=np.float64)[indexer.TEXT_EMB_DIM:]
    norm = np.linalg.norm(half)
    return (half / norm if norm else half).astype(np.float32)


def export(corpus_dir: Path = CORPUS_DIR) -> int:
    """Write every tutorial that has a video and steps, bar the excluded. Return the step count."""
    tutorials, images = [], []
    with get_db_session() as session:
        rows = [t for t in session.query(TutorialDB)
                if (t.meta or {}).get("video_id") and t.steps
                and t.meta["video_id"] not in EXCLUDED_VIDEO_IDS]
        for t in sorted(rows, key=lambda t: t.meta["video_id"]):
            steps = sorted(t.steps, key=lambda s: s.step_number)
            if any(s.embedding is None for s in steps):
                raise SystemExit(f"{t.title}: a step has no embedding; reindex first.")
            tutorials.append({
                "id": t.id,
                "video_id": t.meta["video_id"],
                "title": t.title,
                "steps": [{f: getattr(s, f) for f in STEP_FIELDS} for s in steps],
            })
            images += [image_half(s.embedding) for s in steps]
    corpus_dir.mkdir(exist_ok=True)
    (corpus_dir / "corpus.json").write_text(
        json.dumps({"tutorials": tutorials}, indent=1, ensure_ascii=False) + "\n")
    np.save(corpus_dir / "image_embeddings.npy", np.stack(images))
    return len(images)


def read(corpus_dir: Path = CORPUS_DIR) -> list[tuple[Tutorial, np.ndarray]]:
    """Each tutorial with its steps' image vectors."""
    data = json.loads((corpus_dir / "corpus.json").read_text())
    images = np.load(corpus_dir / "image_embeddings.npy")
    out, start = [], 0
    for t in data["tutorials"]:
        tutorial = Tutorial(
            id=t["id"],
            # Built from the id: the URLs people paste can carry a share-tracking code.
            source_url=f"https://www.youtube.com/watch?v={t['video_id']}",
            title=t["title"],
            meta={"video_id": t["video_id"]},
            steps=[Step(tutorial_id=t["id"], **s) for s in t["steps"]],
        )
        end = start + len(tutorial.steps)
        out.append((tutorial, images[start:end]))
        start = end
    if start != len(images):
        raise SystemExit(f"corpus.json has {start} steps but there are {len(images)} image vectors")
    return out


def load(corpus_dir: Path = CORPUS_DIR) -> int:
    """Index the corpus into an empty database. Return the step count."""
    with get_db_session() as session:
        if session.query(TutorialDB).first():
            raise SystemExit("Target already has tutorials; use an empty database.")
    count = 0
    for tutorial, images in read(corpus_dir):
        texts = [f"{s.title}. {s.description}" for s in tutorial.steps]
        text_embeddings = indexer._get_text_model().encode(texts, convert_to_numpy=True)
        embeddings = [
            indexer._fuse_embeddings(text, image if image.any() else None).tolist()
            for text, image in zip(text_embeddings, images, strict=True)
        ]
        indexer._index_relational(tutorial, embeddings, indexer._centroid(embeddings))
        count += len(embeddings)
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["load", "export"])
    command = parser.parse_args().command
    count = load() if command == "load" else export()
    print(f"{command}: {count} steps")


if __name__ == "__main__":
    main()
