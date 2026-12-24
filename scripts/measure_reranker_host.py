#!/usr/bin/env python3
"""Time one re-ranker next to the text encoder, as the API holds them, and report memory.

    python scripts/measure_reranker_host.py BAAI/bge-reranker-v2-m3

Meant to run in the project's Docker image with CPU and memory limits, to see
whether a model fits the deploy host. Scores the 15 nearest steps to each of the
36 answerable eval questions. No database and no Claude calls. Prints one JSON line.
"""
import json
import resource
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import torch
from sentence_transformers import CrossEncoder, SentenceTransformer

HERE = Path(__file__).parent
FETCH_K = 15  # retriever.FETCH_K; not imported, so the app's settings aren't needed


def peak_mb() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024  # KB on Linux


def main(name: str, encoder_name: str) -> None:
    tutorials = json.loads((HERE / "eval_corpus" / "corpus.json").read_text())["tutorials"]
    steps = [f"{s['title']}. {s['description']}" for t in tutorials for s in t["steps"]]
    queries = json.loads((HERE / "eval_queries.json").read_text())["queries"]
    questions = [q["ticket"] for q in queries if q["coverage"] != "none"]

    start = time.perf_counter()
    encoder = SentenceTransformer(encoder_name, device="cpu")
    model = CrossEncoder(name, device="cpu")
    load_s = time.perf_counter() - start

    step_vecs = encoder.encode(steps, normalize_embeddings=True)
    q_vecs = encoder.encode(questions, normalize_embeddings=True)
    nearest = np.argsort(-q_vecs @ step_vecs.T, axis=1)[:, :FETCH_K]
    model.predict([(questions[0], steps[i]) for i in nearest[0]])  # warm-up, not timed

    seconds = []
    for q, idx in zip(questions, nearest):
        t0 = time.perf_counter()
        model.predict([(q, steps[i]) for i in idx], activation_fn=torch.nn.Identity())
        seconds.append(time.perf_counter() - t0)
    print(json.dumps({
        "model": name, "torch_threads": torch.get_num_threads(), "load_s": round(load_s, 1),
        "median_ms": round(statistics.median(seconds) * 1000),
        "p90_ms": round(sorted(seconds)[int(len(seconds) * 0.9)] * 1000),
        "peak_mb": peak_mb(),
    }))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
