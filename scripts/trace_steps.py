#!/usr/bin/env python3
"""Show where each eval question's answering steps drop out of retrieval.

    python scripts/trace_steps.py q14 q22        # these questions
    python scripts/trace_steps.py --misses       # every labelled question that misses

Follows each step in a question's expected_steps through the retriever's stages,
without HyDE (no Claude calls), and prints the first stage it fails:

  prefilter  its tutorial isn't among the TOP_TUTORIALS nearest centroids
  fetch      not among the FETCH_K nearest steps searched
  cutoff     distance over MAX_DISTANCE
  ce gate    cross-encoder score under the keep floor
  dedup      dropped as a near-duplicate of a better step
  top k      kept, but ranked below TOP_K
  returned   in the result, at its rank

Needs DATABASE_URL loaded with `scripts/eval_corpus.py load`.
"""
import argparse
import json
from pathlib import Path

from sqlalchemy import select

from stepwise.config import settings
from stepwise.indexing import get_db_session
from stepwise.models import StepDB, TutorialDB
from stepwise.retrieval import retriever as r

QUERIES = Path(__file__).parent / "eval_queries.json"


def steps_by_label(library_id: str) -> dict[str, StepDB]:
    with get_db_session() as s:
        rows = s.execute(select(StepDB, TutorialDB.meta).join(
            TutorialDB, StepDB.tutorial_id == TutorialDB.id).where(
            StepDB.library_id == library_id)).all()
        for step, _ in rows:
            s.expunge(step)
    return {f"{(meta or {}).get('video_id')}#{step.step_number}": step for step, meta in rows}


def trace(q: dict, by_label: dict, lib: str) -> list[str]:
    emb = r._get_text_model().encode(q["ticket"], convert_to_numpy=True).tolist()
    searched = r._relevant_tutorial_ids(emb, lib, exclude_id=None)
    # Every step's distance, nearest first, within the searched tutorials.
    dist = r._text_distance(StepDB.embedding, emb)
    query = select(StepDB.id, dist).where(StepDB.library_id == lib, StepDB.embedding.isnot(None))
    if searched:
        query = query.where(StepDB.tutorial_id.in_(searched))
    with get_db_session() as s:
        ranked = s.execute(query.order_by(dist)).all()
    rank_of = {sid: (i, d) for i, (sid, d) in enumerate(ranked, 1)}

    docs, metas, _, timing = r._lookup(q["ticket"], lib, None, r.TOP_K, [], use_hyde=False)
    returned = [m["step_id"] for m in metas]
    ce = timing["ce_scores"]
    top_ce = max(ce.values()) if ce else None
    floor = None if top_ce is None else max(r.MIN_CE_SCORE, top_ce - r.CE_DROP_GAP)

    lines = []
    for label in q["expected_steps"]:
        step = by_label[label]
        doc = f"{step.title}. {step.description}"
        own_ce = float(r._get_cross_encoder().predict([(q["ticket"], doc)])[0])
        rank, d = rank_of.get(step.id, (None, None))
        if searched and step.tutorial_id not in searched:
            stage = "prefilter"
        elif rank is None or rank > r.FETCH_K:
            stage = f"fetch (distance rank {rank})"
        elif d > r.MAX_DISTANCE:
            stage = f"cutoff (distance {d:.3f})"
        elif step.id in returned:
            stage = f"returned at {returned.index(step.id) + 1}"
        elif floor is not None and own_ce < floor:
            stage = f"ce gate ({own_ce:.2f} < floor {floor:.2f})"
        elif step.id in ce and own_ce < sorted(ce.values())[-min(len(ce), r.TOP_K)]:
            stage = "top k"
        else:
            stage = "dedup"
        dist_txt = f"{d:.3f}" if d is not None else "-"
        lines.append(f"    {label:<16} {stage:<34} dist {dist_txt}  ce {own_ce:+.2f}"
                     f"  {step.title[:50]}")
    head = (f"{q['id']} {q['ticket']}\n    prefilter: "
            + (f"{len(searched)} tutorials" if searched else "whole library")
            + (f"  |  top CE {top_ce:+.2f}" if top_ce is not None else "  |  nothing kept"))
    return [head, *lines]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--misses", action="store_true",
                        help="every labelled question whose answering steps aren't returned")
    args = parser.parse_args()

    lib = settings.default_library_id
    by_label = steps_by_label(lib)
    for q in json.loads(QUERIES.read_text())["queries"]:
        if not q.get("expected_steps") or (args.ids and q["id"] not in args.ids):
            continue
        lines = trace(q, by_label, lib)
        if args.misses and any("returned" in line for line in lines[1:]):
            continue
        print("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
