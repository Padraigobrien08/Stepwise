#!/usr/bin/env python3
"""List the eval questions whose labels are worth a second look.

    python scripts/check_eval_labels.py            # every question with a warning
    python scripts/check_eval_labels.py q12 q24    # these, warning or not

Scores each question in eval_queries.json against every step of the intended
corpus with the cross-encoder, so it can find steps retrieval misses. No database
and no Claude calls.

Write your labels first. The cross-encoder is also the retriever's re-ranker, so a
warning is a reason to read the step, not evidence that the label is wrong, and
labels changed just to silence it would make the eval agree with the system it tests.
"""
import argparse
import json
from pathlib import Path

from eval_corpus import read

QUERIES = Path(__file__).parent / "eval_queries.json"
# The cross-encoder's score is a logit: above 0 it calls the step relevant.
RELEVANT = 0.0
SHOWN = 3


def warnings(query: dict, best: dict[str, float]) -> list[str]:
    """Why this label needs a look. ``best`` is each tutorial's top step score."""
    expected = query.get("expected_video_ids") or []
    top = max(best, key=best.get)
    if query["coverage"] == "none":
        return ["marked not covered, but a step looks relevant"] if best[top] > RELEVANT else []
    out = []
    if top not in expected:
        out.append("the best match is in a tutorial that isn't listed")
    if all(best.get(v, RELEVANT) <= RELEVANT for v in expected):
        out.append("no step in the listed tutorials looks relevant")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ids", nargs="*", help="question ids to show (default: all with warnings)")
    ids = parser.parse_args().ids

    data = json.loads(QUERIES.read_text())
    unknown = set(ids) - {q["id"] for q in data["queries"]}
    if unknown:
        parser.error(f"no such question: {', '.join(sorted(unknown))}")

    steps = [(t.meta["video_id"], t.title, s) for t, _ in read() for s in t.steps
             if t.meta["video_id"] in data["intended_corpus_video_ids"]]

    from stepwise.ml.registry import get_cross_encoder
    model = get_cross_encoder()

    shown = 0
    for q in data["queries"]:
        if ids and q["id"] not in ids:
            continue
        scores = model.predict([(q["ticket"], f"{s.title}. {s.description}") for _, _, s in steps])
        ranked = sorted(zip(scores.tolist(), steps), key=lambda pair: pair[0], reverse=True)
        best: dict[str, float] = {}
        for score, (video, _, _) in ranked:
            best.setdefault(video, score)
        found = warnings(q, best)
        if not found and not ids:
            continue
        shown += 1
        print(f"\n{q['id']}  {q['ticket']}")
        print(f"  label: {q['coverage']}, {', '.join(q['expected_video_ids']) or 'no tutorials'}")
        for warning in found:
            print(f"  ! {warning}")
        for score, (video, title, s) in ranked[:SHOWN]:
            print(f"  {score:5.1f}  {video} #{s.step_number} ({title[:40]})")
            print(f"         {s.title}. {s.description}")
    total = len(ids) or len(data["queries"])
    print(f"\n{shown} of {total} questions shown.")


if __name__ == "__main__":
    main()
