#!/usr/bin/env python3
"""Compare cross-encoders on telling answerable questions from uncovered ones.

    python scripts/compare_rerankers.py    # rewrites docs/eval/reranker_comparison.json

Each model scores the FETCH_K nearest steps to every eval question. A useful
re-ranker gives an answerable question a higher best score than an uncovered one,
so the main measure is AUC: how often that is true over all such pairs (0.5 is
chance). It needs no score threshold, which matters because each model scores on its
own scale. ``top_step`` is how often an answerable question's best-scoring step comes
from a tutorial that answers it. ``step_hits`` is how often a step labelled as
answering it (expected_steps) is among its TOP_K best-scoring candidates. That is
measured before any score gate, since each model's gates would sit on its own scale.

No database and no Claude calls. Downloads about 3.5 GB of models the first time.
"""
import json
import statistics
import time
from pathlib import Path

import numpy as np
import torch
from eval_corpus import read
from sentence_transformers import CrossEncoder

from stepwise.indexing.indexer import _get_text_model
from stepwise.retrieval.retriever import FETCH_K, TOP_K

QUERIES = Path(__file__).parent / "eval_queries.json"
RESULTS = Path(__file__).parent.parent / "docs" / "eval" / "reranker_comparison.json"
TUNED_ON = 25  # q01-q25 set the current thresholds; the rest are held out
MODELS = {  # name: pinned revision
    "cross-encoder/ms-marco-MiniLM-L6-v2": "233902d25c440f23af6f7d6e94d2946bac0bee0a",  # in use
    "cross-encoder/ms-marco-MiniLM-L12-v2": "7b0235231ca2674cb8ca8f022859a6eba2b1c968",
    "BAAI/bge-reranker-base": "2cfc18c9415c912f9d8155881c133215df768a70",
    "BAAI/bge-reranker-v2-m3": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
}


def auc(positive: list[float], negative: list[float]) -> float:
    """Share of (positive, negative) pairs the positive wins; a tie is half a win."""
    wins = sum((p > n) + (p == n) / 2 for p in positive for n in negative)
    return wins / (len(positive) * len(negative))


def hit(row: dict) -> bool:
    """An answering step is among the TOP_K best-scoring candidates."""
    return row["step_rank"] is not None and row["step_rank"] <= TOP_K


def summarise(rows: list[dict]) -> dict:
    covered = [r for r in rows if r["covered"]]
    labelled = [r for r in covered if r["labelled"]]
    return {
        "auc": round(auc([r["best"] for r in covered],
                         [r["best"] for r in rows if not r["covered"]]), 3),
        "top_step": f"{sum(r['right_tutorial'] for r in covered)}/{len(covered)}",
        "step_hits": f"{sum(hit(r) for r in labelled)}/{len(labelled)}",
    }


def main() -> None:
    queries = json.loads(QUERIES.read_text())["queries"]
    steps = [(t.meta["video_id"], f"{s.title}. {s.description}", s.step_number)
             for t, _images in read() for s in t.steps]
    encode = _get_text_model().encode
    step_vectors = encode([text for _, text, _ in steps], normalize_embeddings=True)
    query_vectors = encode([q["ticket"] for q in queries], normalize_embeddings=True)
    nearest = np.argsort(-query_vectors @ step_vectors.T, axis=1)[:, :FETCH_K]

    results = {}
    for name, revision in MODELS.items():
        model = CrossEncoder(name, revision=revision, device="cpu")
        rows, seconds = [], []
        for query, candidates in zip(queries, nearest):
            pairs = [(query["ticket"], steps[i][1]) for i in candidates]
            start = time.perf_counter()
            scores = model.predict(pairs, activation_fn=torch.nn.Identity())
            seconds.append(time.perf_counter() - start)
            best = int(np.argmax(scores))
            order = [candidates[i] for i in np.argsort(-scores)]
            answering = set(query.get("expected_steps", []))
            rows.append({
                "id": query["id"],
                "covered": query["coverage"] != "none",
                "best": round(float(scores[best]), 3),
                "right_tutorial": steps[candidates[best]][0] in query["expected_video_ids"],
                "labelled": bool(answering),
                # Rank of the first answering step once the model orders the candidates.
                "step_rank": next((rank for rank, i in enumerate(order, 1)
                                   if f"{steps[i][0]}#{steps[i][2]}" in answering), None),
            })
        results[name] = {
            "revision": revision,
            "tuned_on": summarise(rows[:TUNED_ON]),
            "held_out": summarise(rows[TUNED_ON:]),
            "all": summarise(rows),
            "median_ms_per_search": round(statistics.median(seconds) * 1000),
            "questions": rows,
        }
        print(name, {k: v for k, v in results[name].items() if k != "questions"}, flush=True)

    RESULTS.write_text(json.dumps(
        {"fetch_k": FETCH_K, "torch_threads": torch.get_num_threads(), "models": results},
        indent=1) + "\n")


if __name__ == "__main__":
    main()
