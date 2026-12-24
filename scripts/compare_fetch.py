#!/usr/bin/env python3
"""Compare fetching re-rank candidates by vector, by keyword, and by both.

    python scripts/compare_fetch.py     # prints a summary; writes docs/eval/fetch_comparison.json

For every eval question, candidates come three ways: the vector top FETCH_K within
MAX_DISTANCE (what the retriever does now), the Postgres full-text top FETCH_K, and
the union of both. Each set goes through the retriever's own cross-encoder gates and
dedup, and the top TOP_K are kept, as `_lookup` does (the tutorial pre-filter is left
out: it acts on 1 of the 56 questions). Reports recall@FETCH_K per fetch, step hits
after re-ranking, and how many uncovered questions return any step.

No Claude calls. Needs DATABASE_URL loaded with `scripts/eval_corpus.py load`.
"""
import json
from pathlib import Path

from sqlalchemy import Text, cast, func, literal_column, select

from stepwise.config import settings
from stepwise.indexing import get_db_session
from stepwise.models import StepDB, TutorialDB
from stepwise.retrieval import retriever as r

HERE = Path(__file__).parent
QUERIES = HERE / "eval_queries.json"
RESULTS = HERE.parent / "docs" / "eval" / "fetch_comparison.json"
TUNED_ON = 25  # q01-q25 set the current thresholds; the rest are held out


def _meta(step: StepDB) -> dict:
    return {"step_id": step.id, "tutorial_id": step.tutorial_id, "step_number": step.step_number}


def keyword_fetch(question: str, library_id: str) -> list[tuple]:
    """Full-text top FETCH_K as (doc, meta, distance=None) triples.

    The question's words are OR-ed: plainto_tsquery ANDs them, and a support
    question rarely shares every word with the step that answers it.
    """
    english = literal_column("'english'::regconfig")
    tsv = func.to_tsvector(english, StepDB.title + ". " + StepDB.description)
    any_word = func.replace(cast(func.plainto_tsquery(english, question), Text), "&", "|")
    tsq = func.to_tsquery(english, any_word)
    rank = func.ts_rank_cd(tsv, tsq)
    with get_db_session() as s:
        rows = s.execute(select(StepDB).where(
            StepDB.library_id == library_id, tsv.op("@@")(tsq)).order_by(rank.desc())
            .limit(r.FETCH_K)).scalars().all()
        return [(f"{st.title}. {st.description}", _meta(st), None) for st in rows]


def vector_fetch(question: str, library_id: str) -> list[tuple]:
    emb = r._get_text_model().encode(question, convert_to_numpy=True).tolist()
    docs, metas, dists = r._search_steps(emb, library_id, None)
    return [(d, m, x) for d, m, x in zip(docs, metas, dists) if x <= r.MAX_DISTANCE]


def rerank(question: str, triples: list[tuple]) -> list[dict]:
    """The retriever's gates, dedup and top-k, applied to any candidate set."""
    if not triples:
        return []
    scores = r._get_cross_encoder().predict([(question, d) for d, _, _ in triples]).tolist()
    ranked = sorted(zip(triples, scores), key=lambda x: x[1], reverse=True)
    if ranked[0][1] < r.MIN_CE_SCORE:
        return []
    floor = max(r.MIN_CE_SCORE, ranked[0][1] - r.CE_DROP_GAP)
    kept = r._dedup_results([t for t, s in ranked if s >= floor])
    return [m for _, m, _ in kept[: r.TOP_K]]


def main() -> None:
    lib = settings.default_library_id
    with get_db_session() as s:
        video = {t.id: (t.meta or {}).get("video_id") for t in s.query(TutorialDB).all()}
    label = lambda m: f"{video[m['tutorial_id']]}#{m['step_number']}"  # noqa: E731

    rows = []
    for q in json.loads(QUERIES.read_text())["queries"]:
        vec, kw = vector_fetch(q["ticket"], lib), keyword_fetch(q["ticket"], lib)
        seen = {m["step_id"] for _, m, _ in vec}
        union = vec + [t for t in kw if t[1]["step_id"] not in seen]
        answering = set(q.get("expected_steps", []))
        row = {"id": q["id"], "coverage": q["coverage"]}
        for name, cands in (("vector", vec), ("keyword", kw), ("union", union)):
            kept = rerank(q["ticket"], cands)
            row[name] = {
                "fetched": any(label(m) in answering for _, m, _ in cands),
                "hit": any(label(m) in answering for m in kept),
                "returns_steps": bool(kept),
                "added": len(cands) - len(vec) if name == "union" else None,
            }
        rows.append(row)

    def count(rows, name, key):
        return sum(r_[name][key] for r_ in rows)

    labelled = [x for x in rows if x["coverage"] != "none"]
    uncovered = [x for x in rows if x["coverage"] == "none"]
    held_out = [x for x in labelled if int(x["id"][1:]) > TUNED_ON]
    summary = {name: {
        "fetched": f"{count(labelled, name, 'fetched')}/{len(labelled)}",
        "step_hits": f"{count(labelled, name, 'hit')}/{len(labelled)}",
        "held_out_step_hits": f"{count(held_out, name, 'hit')}/{len(held_out)}",
        "uncovered_returning_steps": f"{count(uncovered, name, 'returns_steps')}/{len(uncovered)}",
    } for name in ("vector", "keyword", "union")}
    changed = {name: [x["id"] for x in labelled if x[name]["hit"] != x["vector"]["hit"]]
               for name in ("keyword", "union")}
    RESULTS.write_text(json.dumps({"summary": summary, "changed_vs_vector": changed,
                                   "questions": rows}, indent=1) + "\n")
    print(json.dumps({"summary": summary, "changed_vs_vector": changed}, indent=1))


if __name__ == "__main__":
    main()
