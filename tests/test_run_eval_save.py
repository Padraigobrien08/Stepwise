"""run_eval.py saves each auto-scored run, with every case, to eval_runs."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from stepwise.indexing.indexer import get_db_session
from stepwise.models import EvalRunDB

SCRIPTS = Path(__file__).parent.parent / "scripts"
_spec = importlib.util.spec_from_file_location("run_eval", SCRIPTS / "run_eval.py")
run_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_eval)

QUERIES = json.loads((SCRIPTS / "eval_queries.json").read_text())["queries"]
BY_TICKET = {q["ticket"]: q for q in QUERIES}
ERRORING = QUERIES[0]["id"]


class FakeRunner:
    """Covered queries find an expected tutorial at rank 2; uncovered find nothing."""

    def __init__(self, _clean_corpus, use_hyde=True):
        pass

    def run(self, query, top_k):
        q = BY_TICKET[query]
        if q["id"] == ERRORING:
            raise RuntimeError("retriever down")
        if q["coverage"] == "none":
            return {"answer": "", "steps": []}
        steps = [{"step_id": f"{q['id']}-a", "video_id": "unrelated", "text": "long text"},
                 {"step_id": f"{q['id']}-b", "video_id": q["expected_video_ids"][0],
                  "distance": 0.5, "ce_score": 3.0, "text": "long text"}]
        return {"answer": "", "steps": steps}


@pytest.fixture
def run_main(monkeypatch):
    """Run main() in-process with the fake runner; remove the JSON file it writes."""
    before = set(SCRIPTS.glob("eval_results_*.json"))
    monkeypatch.setattr(run_eval, "InProcessRunner", FakeRunner)

    def _main(*flags):
        """Return main()'s exit code and the JSON results it wrote."""
        monkeypatch.setattr("sys.argv", ["run_eval.py", "--in-process", *flags])
        code = run_eval.main()
        (written,) = set(SCRIPTS.glob("eval_results_*.json")) - before
        return code, json.loads(written.read_text())

    yield _main
    for path in set(SCRIPTS.glob("eval_results_*.json")) - before:
        path.unlink()


def _run_ids() -> set[str]:
    with get_db_session() as s:
        return set(s.scalars(EvalRunDB.__table__.select().with_only_columns(EvalRunDB.id)))


def test_saves_the_run_and_every_case(run_main):
    before = _run_ids()
    code, results_file = run_main()
    assert code == 0
    (run_id,) = _run_ids() - before

    with get_db_session() as s:
        run = s.get(EvalRunDB, run_id)
        assert run.dataset_path == "scripts/eval_queries.json"
        assert run.dataset_sha256 == hashlib.sha256(
            (SCRIPTS / "eval_queries.json").read_bytes()).hexdigest()
        assert run.config["transport"] == "in-process" and run.config["top_k"] == 5
        assert run.finished_at >= run.created_at
        assert len(run.cases) == len(QUERIES)

        assert run.metrics == results_file["metrics"]

        cases = {c.case_id: c for c in run.cases}
        failed = cases[ERRORING]
        assert (failed.verdict, failed.error, failed.retrieved) == ("ERROR", "retriever down", [])
        covered = next(c for c in run.cases if c.coverage != "none" and c.case_id != ERRORING)
        assert (covered.verdict, covered.first_hit_rank) == ("PARTIAL", 2)
        assert covered.retrieved[1] == {
            "step_id": f"{covered.case_id}-b", "tutorial_id": None,
            "video_id": BY_TICKET[covered.query]["expected_video_ids"][0],
            "step_number": None, "distance": 0.5, "ce_score": 3.0}
        uncovered = next(c for c in run.cases if c.coverage == "none")
        assert (uncovered.verdict, uncovered.first_hit_rank) == ("PASS", None)


def test_no_save_writes_nothing(run_main):
    before = _run_ids()
    code, _ = run_main("--no-save")
    assert code == 0
    assert _run_ids() == before


def test_first_hit_rank():
    assert run_eval.first_hit_rank(["x", "a", "a"], {"a"}) == 2
    assert run_eval.first_hit_rank(["x"], {"a"}) is None
    assert run_eval.first_hit_rank([], set()) is None



def test_first_step_rank_matches_video_and_step_number():
    got = [{"video_id": "v", "step_number": 3}, {"video_id": "w", "step_number": 4},
           {"video_id": "v", "step_number": 4}]
    assert run_eval.first_step_rank(got, {"v#4"}) == 3  # w#4: right number, wrong video
    assert run_eval.first_step_rank(got, {"v#9"}) is None
    assert run_eval.first_step_rank(got, set()) is None


def test_step_retrieval_counts_only_labelled_answerable_questions():
    def case(id, coverage, labelled, step_rank, tutorial_hit, score="PASS"):
        return {"id": id, "score": score, "coverage": coverage, "step_labelled": labelled,
                "first_step_rank": step_rank, "expected_in_top_k": tutorial_hit}

    m = run_eval.compute_metrics([
        case("a", "full", True, 1, True),
        case("b", "full", True, 3, True),
        case("c", "partial", True, None, True, "PARTIAL"),  # right tutorial, wrong steps
        case("d", "full", True, None, False, "MISS"),
        case("e", "full", False, None, True),             # no labels: not counted
        case("f", "none", False, None, False),
    ])["step_retrieval"]
    assert (m["total"], m["hit"], m["at_1"], m["tutorial_only"]) == (4, 2, 1, ["c"])


def test_every_answerable_question_has_step_labels():
    missing = [q["id"] for q in QUERIES if q["coverage"] != "none" and not q.get("expected_steps")]
    assert missing == []
