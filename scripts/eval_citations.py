#!/usr/bin/env python3
"""Checks the source numbers in real chat answers. Makes paid Claude calls.

Runs the answerable questions in scripts/eval_queries.json (coverage "full" or
"partial") through query_steps_stream, the chat page's path, and checks each answer:

- cites:     it has at least one source number, unless it says the tutorials
             don't cover the question (a heuristic, so read those answers)
- in range:  every number is a step that was sent (1..n)
- no jargon: it doesn't call the steps "context", a word users never see

Questions that find no steps get no answer and no Claude call, so they are
counted but not checked.

The retrieval eval never looks at answer text, so this is the only check on it.
Each answer is saved with its steps in scripts/citation_results_<time>.json, to be
read as well as counted: these checks can't tell whether a number supports its claim.

Needs DATABASE_URL (a database loaded with `scripts/eval_corpus.py load`) and
ANTHROPIC_API_KEY. Stops before the next question once --budget dollars are spent.

  python scripts/eval_citations.py --budget 0.50
"""

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).parent
CHECKS = ("cites", "in_range", "no_jargon")
CODE = re.compile(r"`[^`\n]+`")
CITE = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
# "The tutorials don't cover ...", "doesn't mention", "no information about".
# A heuristic, so the saved answers are worth reading too.
REFUSAL = re.compile(
    r"\b(don't|do not|doesn't|does not|didn't|no)\b[^.]{0,60}"
    r"\b(answer|cover|mention|explain|include|address|show|describe|information)", re.I)


def citations(answer: str) -> list[int]:
    """Source numbers in the answer, outside code terms, as the page reads them."""
    prose = CODE.sub("", answer)
    return [int(n) for m in CITE.finditer(prose) for n in m.group(1).split(",")]


def ask(retriever, question: str) -> tuple[dict, float]:
    """Runs one question through the chat stream. Returns (steps and answer, cost)."""
    steps, parts = [], []
    gen = retriever.query_steps_stream(question, library_id=retriever.settings.default_library_id)
    while True:
        try:
            event = json.loads(next(gen).removeprefix("data: "))
        except StopIteration as done:
            cost = done.value or 0.0
            break
        if event["type"] == "steps":
            steps = event["steps"]
        elif event["type"] == "token":
            parts.append(event["text"])
    return {"steps": [{"n": i, "tutorial": s["tutorial_title"], "text": s["text"]}
                      for i, s in enumerate(steps, 1)],
            "answer": "".join(parts)}, cost


def check(answer: str, step_count: int) -> dict:
    nums = citations(answer)
    refusal = bool(REFUSAL.search(answer))
    return {
        "numbers": nums,
        "refusal": refusal,
        "cites": bool(nums) or refusal,
        "in_range": all(1 <= n <= step_count for n in nums),
        "no_jargon": not re.search(r"\bcontext\b", CODE.sub("", answer), re.I),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--budget", type=float, default=0.50, help="dollars to stop at")
    parser.add_argument("--limit", type=int, help="ask only the first N questions")
    args = parser.parse_args()

    from stepwise.retrieval import retriever  # loads models; after argparse so --help is quick

    queries = json.loads((HERE / "eval_queries.json").read_text())["queries"]
    questions = [q for q in queries if q["coverage"] in ("full", "partial")][: args.limit]
    results, spent = [], 0.0
    for q in questions:
        if spent >= args.budget:
            print(f"Stopped: ${spent:.4f} spent, budget ${args.budget:.2f}", file=sys.stderr)
            break
        out, cost = ask(retriever, q["ticket"])
        spent += cost
        row = {"id": q["id"], "coverage": q["coverage"], "question": q["ticket"], **out,
               "cost": round(cost, 6)}
        if not out["steps"]:
            results.append({**row, "no_steps": True})
            print(f"{q['id']:>4} {q['coverage']:<7} no steps found", file=sys.stderr)
            continue
        verdict = check(out["answer"], len(out["steps"]))
        results.append({**row, "no_steps": False, **verdict})
        flags = [k for k in CHECKS if not verdict[k]]
        print(f"{q['id']:>4} {q['coverage']:<7} {verdict['numbers']!s:<14} "
              f"{'refusal ' if verdict['refusal'] else ''}"
              f"{'ok' if not flags else 'FAIL ' + ','.join(flags)}", file=sys.stderr)

    checked = [r for r in results if not r["no_steps"]]
    n = len(checked)
    summary = {k: sum(r[k] for r in checked) for k in (*CHECKS, "refusal")}
    report = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": retriever.settings.synthesis_model,
        "system_prompt": retriever.CITED_SYSTEM_PROMPT,
        "questions": len(results), "answers_checked": n, "cost_usd": round(spent, 4),
        "summary": summary, "results": results,
    }
    path = HERE / f"citation_results_{datetime.now(UTC):%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\n{len(results)} questions, {len(results) - n} with no steps, ${spent:.4f}. "
          f"Of {n} answers: " + ", ".join(f"{k} {v}" for k, v in summary.items())
          + f"\nSaved {path.relative_to(HERE.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
