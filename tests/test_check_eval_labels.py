"""Which labels scripts/check_eval_labels.py asks a person to re-read."""

import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "scripts"


@pytest.fixture
def warnings(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))  # it imports eval_corpus as a sibling
    spec = importlib.util.spec_from_file_location("check", SCRIPTS / "check_eval_labels.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.warnings


@pytest.mark.parametrize("coverage, expected, best, count", [
    ("none", [], {"a": -3.0, "b": -8.0}, 0),
    ("none", [], {"a": 4.0, "b": -8.0}, 1),           # maybe covered after all
    ("full", ["a"], {"a": 4.0, "b": 2.0}, 0),
    ("full", ["a", "b"], {"a": -1.0, "b": 2.0}, 0),   # one listed tutorial is enough
    ("full", ["a"], {"a": 2.0, "b": 4.0}, 1),         # b may be missing from the list
    ("partial", ["a"], {"a": -1.0, "b": 4.0}, 2),
])
def test_warnings(warnings, coverage, expected, best, count):
    found = warnings({"coverage": coverage, "expected_video_ids": expected}, best)
    assert len(found) == count
