"""The summary of repeated HyDE eval runs."""

import importlib.util
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from stepwise.indexing.indexer import get_db_session
from stepwise.models import EvalCaseResultDB, EvalRunDB

SCRIPTS = Path(__file__).parent.parent / "scripts"
CONFIG = {"transport": "in-process", "top_k": 5, "clean_corpus": False, "hyde_model": "claude"}
BASELINE = {"a1": "PASS", "a2": "MISS", "n1": "PASS"}  # a*: answerable, n*: not covered


@pytest.fixture
def report(tmp_path, monkeypatch, capsys):
    """Save runs, oldest first, then report on them. Returns (exit code, output)."""
    monkeypatch.syspath_prepend(str(SCRIPTS))  # it imports compare_eval as a sibling
    spec = importlib.util.spec_from_file_location("report_eval", SCRIPTS / "report_eval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"dataset_sha256": "a" * 64, "verdicts": BASELINE}))
    monkeypatch.setattr(module, "BASELINE", baseline)

    def _report(*runs, shas=None):
        now = datetime.now(timezone.utc)
        with get_db_session() as s:
            for i, verdicts in enumerate(runs):
                at = now + timedelta(microseconds=i)
                s.add(EvalRunDB(
                    id=str(uuid.uuid4()), created_at=at, finished_at=at, dataset_path="q.json",
                    dataset_sha256=shas[i] if shas else "a" * 64, config=CONFIG, metrics={},
                    cases=[EvalCaseResultDB(
                        case_id=cid, query=f"question {cid}", verdict=v,
                        coverage="none" if cid[0] == "n" else "full",
                        expected_video_ids=[], retrieved=[],
                    ) for cid, v in verdicts.items()],
                ))
            s.commit()
        code = module.main(["--last", str(len(runs))])
        return code, capsys.readouterr().out

    return _report


def test_shows_each_run_beside_the_baseline(report):
    code, out = report(BASELINE, BASELINE | {"a2": "PASS"}, BASELINE | {"n1": "MISS"})
    assert code == 0
    assert "| Answerable | 1/2 | 1/2 | 2/2 | 1/2 |" in out
    assert "| No-answer | 1/1 | 1/1 | 1/1 | 0/1 |" in out


def test_separates_steady_differences_from_varying_ones(report):
    _, out = report(BASELINE | {"a2": "PASS", "n1": "MISS"}, BASELINE | {"a2": "PASS"})
    steady, varying = out.split("Varied between runs:")
    assert "a2 MISS -> PASS: question a2" in steady
    assert "n1 MISS, PASS: question n1" in varying
    assert "a1" not in out


def test_a_run_with_errors_fails(report):
    code, out = report(BASELINE, BASELINE | {"a1": "ERROR"})
    assert code == 1
    assert "1 question failed to run" in out


def test_refuses_runs_that_used_other_questions(report):
    code, out = report(BASELINE, BASELINE, shas=["b" * 64, "a" * 64])
    assert code == 2
    assert "different questions" in out
