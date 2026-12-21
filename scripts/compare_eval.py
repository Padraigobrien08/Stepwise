#!/usr/bin/env python3
"""Fail if any eval question does worse than in the committed baseline.

    python scripts/run_eval.py --in-process --no-hyde   # saves a run
    python scripts/compare_eval.py                      # latest run against the baseline
    python scripts/compare_eval.py --write-baseline     # accept the latest run as the baseline

Without HyDE a run is repeatable, so there is no tolerance: one question dropping
from PASS to PARTIAL or MISS fails, whatever else improved. To accept a loss, write
a new baseline in the same change, where a reviewer can see which verdicts moved.

Reads runs from DATABASE_URL. Exit code: 0 no question got worse, 1 at least one did,
2 the run can't be compared.
"""
import argparse
import json
import sys
from pathlib import Path

from stepwise.indexing import get_db_session
from stepwise.models import EvalRunDB

BASELINE = Path(__file__).parent / "eval_baseline.json"
RANK = {"PASS": 0, "PARTIAL": 1, "MISS": 2, "ERROR": 3}
# How the run was done. Thresholds and models are left out: changing those is what
# the gate is there to judge.
SAME_CONFIG = ("transport", "top_k", "clean_corpus", "hyde_model")


def load_run(run_id: str | None) -> dict | None:
    """The given run, or the latest one."""
    with get_db_session() as session:
        query = session.query(EvalRunDB)
        if run_id:
            query = query.filter(EvalRunDB.id == run_id)
        run = query.order_by(EvalRunDB.created_at.desc()).first()
        if run is None:
            return None
        cases = sorted(run.cases, key=lambda c: c.case_id)
        return {
            "id": run.id,
            "dataset_sha256": run.dataset_sha256,
            "config": {key: run.config.get(key) for key in SAME_CONFIG},
            "verdicts": {c.case_id: c.verdict for c in cases},
            "queries": {c.case_id: c.query for c in cases},
            "answerable": {c.case_id for c in cases if c.coverage != "none"},
            # The retriever falls back to distance order if the re-ranker fails.
            "reranked": all(s.get("ce_score") is not None for c in cases for s in c.retrieved),
        }


def refusal(run: dict, baseline: dict) -> str | None:
    """Why the two can't be compared, if they can't."""
    if run["dataset_sha256"] != baseline["dataset_sha256"]:
        return ("The run and the baseline used different questions or labels. "
                "Write a new baseline and review its diff.")
    for key in SAME_CONFIG:
        now, before = run["config"][key], baseline["config"][key]
        if now != before:
            return f"{key} is {now!r} in the run but {before!r} in the baseline."
    return None


def report(run: dict, baseline: dict) -> int:
    before, now = baseline["verdicts"], run["verdicts"]
    changed = {c: RANK[now[c]] - RANK[before[c]] for c in now if now[c] != before[c]}
    worse = [c for c, delta in changed.items() if delta > 0]
    better = [c for c, delta in changed.items() if delta < 0]

    print(f"Retrieval eval: {'FAILED' if worse else 'passed'}, "
          f"{len(worse)} worse, {len(better)} better\n")
    print("| Correct | Baseline | This run |\n|---|---|---|")
    groups = {"Answerable": run["answerable"], "No-answer": now.keys() - run["answerable"]}
    for name, ids in groups.items():
        counts = [f"{sum(v[c] == 'PASS' for c in ids)}/{len(ids)}" for v in (before, now)]
        print(f"| {name} | {counts[0]} | {counts[1]} |")
    for title, ids in (("Worse", worse), ("Better", better)):
        if ids:
            print(f"\n{title}:")
        for c in ids:
            print(f"- {c} {before[c]} -> {now[c]}: {run['queries'][c]}")
    if better and not worse:
        print("\nKeep the gain: python scripts/compare_eval.py --write-baseline")
    return 1 if worse else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", help="eval_runs id (default: the latest run)")
    parser.add_argument("--write-baseline", action="store_true",
                        help="Make this run the baseline instead of comparing")
    args = parser.parse_args(argv)

    run = load_run(args.run)
    if run is None:
        print("No such eval run. Run scripts/run_eval.py first.")
        return 2
    if not run["reranked"]:
        print("The re-ranker didn't run, so this isn't the normal pipeline. See the run's log.")
        return 2

    if args.write_baseline:
        if "ERROR" in run["verdicts"].values():
            print("The run has errors, so it can't be the baseline.")
            return 2
        BASELINE.write_text(json.dumps(
            {key: run[key] for key in ("dataset_sha256", "config", "verdicts")}, indent=2) + "\n")
        print(f"Wrote {BASELINE.name} from run {run['id']}")
        return 0

    baseline = json.loads(BASELINE.read_text())
    reason = refusal(run, baseline)
    if reason:
        print(reason)
        return 2
    return report(run, baseline)


if __name__ == "__main__":
    sys.exit(main())
