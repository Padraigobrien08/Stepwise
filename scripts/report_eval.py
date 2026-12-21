#!/usr/bin/env python3
"""Summarise repeated eval runs that use HyDE, beside the no-HyDE baseline.

    for i in 1 2 3; do python scripts/run_eval.py --in-process; done
    python scripts/report_eval.py --last 3

Claude words each hypothetical answer differently, so one run can't tell a real
difference from luck. This lists what differed from the baseline in every run apart
from what varied between runs. It reports and doesn't judge: compare_eval.py is the
gate.

Reads runs from DATABASE_URL. Exit code: 0 reported, 1 some questions failed to run,
2 the runs can't be compared.
"""
import argparse
import json
import sys

from compare_eval import BASELINE, SAME_CONFIG, load_run

from stepwise.indexing import get_db_session
from stepwise.models import EvalRunDB


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--last", type=int, default=3, help="How many of the latest runs")
    args = parser.parse_args(argv)

    with get_db_session() as session:
        latest = session.query(EvalRunDB.id).order_by(EvalRunDB.created_at.desc())
        ids = [row.id for row in latest.limit(args.last)][::-1]
    runs = [load_run(run_id) for run_id in ids]
    baseline = json.loads(BASELINE.read_text())

    if len(runs) < args.last:
        print(f"Only {len(runs)} runs are saved.")
        return 2
    if any(r["dataset_sha256"] != baseline["dataset_sha256"] for r in runs):
        print("Some runs used different questions or labels from the baseline.")
        return 2
    if any(r["config"] != runs[0]["config"] for r in runs):
        print(f"The runs differ in one of: {', '.join(SAME_CONFIG)}.")
        return 2
    if not all(r["reranked"] for r in runs):
        print("The re-ranker didn't run in at least one run. See its log.")
        return 2

    before, queries = baseline["verdicts"], runs[0]["queries"]
    verdicts = [r["verdicts"] for r in runs]
    print(f"HyDE model: {runs[0]['config']['hyde_model']}\n")
    print("| Correct | No HyDE | " + " | ".join(f"Run {i}" for i in range(1, len(runs) + 1)) + " |")
    print("|---" * (len(runs) + 2) + "|")
    answerable = runs[0]["answerable"]
    for name, ids in (("Answerable", answerable), ("No-answer", queries.keys() - answerable)):
        counts = [f"{sum(v[c] == 'PASS' for c in ids)}/{len(ids)}" for v in (before, *verdicts)]
        print(f"| {name} | " + " | ".join(counts) + " |")

    seen = {c: [v[c] for v in verdicts] for c in queries}
    print("\nDifferent from no HyDE in every run:")
    for c, results in seen.items():
        if len(set(results)) == 1 and results[0] != before[c]:
            print(f"- {c} {before[c]} -> {results[0]}: {queries[c]}")
    print("\nVaried between runs:")
    for c, results in seen.items():
        if len(set(results)) > 1:
            print(f"- {c} {', '.join(results)}: {queries[c]}")

    errors = sum(results.count("ERROR") for results in seen.values())
    if errors:
        print(f"\n{errors} question{'s' * (errors > 1)} failed to run, so the counts are too low.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
