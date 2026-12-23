#!/usr/bin/env python3
"""Show each answerable eval question with every step of its expected tutorials.

    python scripts/label_steps.py              # every answerable question
    python scripts/label_steps.py q05 q33      # these
    python scripts/label_steps.py --full       # with each step's description

For writing and reviewing `expected_steps` in eval_queries.json: the steps that
answer the question on their own, as "<video_id>#<step_number>". Labelled steps
are marked with *. Shows no retrieval or cross-encoder scores, on purpose: labels
read off the system under test would make the eval agree with it.
"""
import argparse
import json
from pathlib import Path

HERE = Path(__file__).parent
QUERIES = HERE / "eval_queries.json"
# Read directly: eval_corpus.read() loads the app's settings and the image vectors.
CORPUS = HERE / "eval_corpus" / "corpus.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("ids", nargs="*", help="question ids, e.g. q05")
    parser.add_argument("--full", action="store_true", help="show step descriptions")
    args = parser.parse_args()

    tutorials = {t["video_id"]: t for t in json.loads(CORPUS.read_text())["tutorials"]}
    for q in json.loads(QUERIES.read_text())["queries"]:
        if q["coverage"] == "none" or (args.ids and q["id"] not in args.ids):
            continue
        labelled = set(q.get("expected_steps", []))
        print(f"\n{q['id']} ({q['coverage']}): {q['ticket']}")
        for vid in q["expected_video_ids"]:
            t = tutorials[vid]
            print(f"  {vid}  {t['title']}")
            for s in t["steps"]:
                key = f"{vid}#{s['step_number']}"
                print(f"   {'*' if key in labelled else ' '} {s['step_number']:>3}  {s['title']}")
                if args.full:
                    print(f"         {s['description']}")


if __name__ == "__main__":
    main()
