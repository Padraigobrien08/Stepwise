"""The eval gate: which runs it fails, and which it refuses to compare."""

import importlib.util
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from stepwise.indexing.indexer import get_db_session
from stepwise.models import EvalCaseResultDB, EvalRunDB

_path = Path(__file__).parent.parent / "scripts" / "compare_eval.py"
_spec = importlib.util.spec_from_file_location("compare_eval", _path)
compare_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compare_eval)

CONFIG = {"transport": "in-process", "top_k": 5, "clean_corpus": False, "hyde_model": None}
VERDICTS = {"a1": "PASS", "a2": "PARTIAL", "n1": "PASS"}  # a*: answerable, n*: not covered


@pytest.fixture
def compare(tmp_path, monkeypatch, capsys):
    """Save a run, then run the script on it. Returns (exit code, output)."""
    baseline = tmp_path / "baseline.json"
    monkeypatch.setattr(compare_eval, "BASELINE", baseline)

    def _compare(verdicts, *flags, config=CONFIG, sha="a" * 64, ce_score=1.0):
        run_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with get_db_session() as s:
            s.add(EvalRunDB(
                id=run_id, created_at=now, finished_at=now + timedelta(seconds=1),
                dataset_path="q.json", dataset_sha256=sha, config=config, metrics={},
                cases=[EvalCaseResultDB(
                    case_id=cid, query=f"question {cid}", verdict=v,
                    coverage="none" if cid[0] == "n" else "full", expected_video_ids=[],
                    retrieved=[{"step_id": "s", "ce_score": ce_score}],
                ) for cid, v in verdicts.items()],
            ))
            s.commit()
        code = compare_eval.main(["--run", run_id, *flags])
        return code, capsys.readouterr().out

    code, _ = _compare(VERDICTS, "--write-baseline")
    assert code == 0 and json.loads(baseline.read_text())["verdicts"] == VERDICTS
    return _compare


def test_same_verdicts_pass(compare):
    code, out = compare(VERDICTS)
    assert code == 0
    assert "1/2" in out and "1/1" in out


@pytest.mark.parametrize("case, verdict", [
    ("a1", "PARTIAL"), ("a1", "MISS"), ("a2", "MISS"), ("n1", "MISS"), ("a2", "ERROR"),
])
def test_any_question_getting_worse_fails(compare, case, verdict):
    code, out = compare(VERDICTS | {case: verdict})
    assert code == 1
    assert f"{case} {VERDICTS[case]} -> {verdict}: question {case}" in out


def test_an_improvement_does_not_offset_a_loss(compare):
    code, out = compare({"a1": "MISS", "a2": "PASS", "n1": "PASS"})
    assert code == 1
    assert "a2 PARTIAL -> PASS" in out


def test_improvement_alone_passes_and_suggests_a_new_baseline(compare):
    code, out = compare(VERDICTS | {"a2": "PASS"})
    assert code == 0
    assert "--write-baseline" in out


@pytest.mark.parametrize("change, reason", [
    ({"sha": "b" * 64}, "different questions"),
    ({"config": CONFIG | {"hyde_model": "claude"}}, "hyde_model"),
    ({"config": CONFIG | {"top_k": 10}}, "top_k"),
    ({"ce_score": None}, "re-ranker"),
])
def test_refuses_runs_that_are_not_comparable(compare, change, reason):
    code, out = compare(VERDICTS, **change)
    assert code == 2
    assert reason in out


def test_a_run_with_errors_cannot_become_the_baseline(compare):
    code, out = compare(VERDICTS | {"a1": "ERROR"}, "--write-baseline")
    assert code == 2
    assert compare(VERDICTS)[0] == 0  # the old baseline is still there
