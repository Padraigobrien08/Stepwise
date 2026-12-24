"""The AUC behind scripts/compare_rerankers.py."""

import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "scripts"


@pytest.mark.parametrize("positive, negative, expected", [
    ([3, 2], [1, 0], 1.0),       # every answerable question scores higher
    ([0], [1], 0.0),
    ([1, 1], [1], 0.5),          # ties carry no information
    ([3, 0], [1, 2], 0.5),       # one wins both pairs, the other loses both
])
def test_auc(monkeypatch, positive, negative, expected):
    monkeypatch.syspath_prepend(str(SCRIPTS))  # it imports eval_corpus as a sibling
    spec = importlib.util.spec_from_file_location("rerankers", SCRIPTS / "compare_rerankers.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.auc(positive, negative) == expected


@pytest.mark.parametrize("rank, expected", [(1, True), (5, True), (6, False), (None, False)])
def test_a_step_hit_is_an_answering_step_in_the_top_5(monkeypatch, rank, expected):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("rerankers", SCRIPTS / "compare_rerankers.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.hit({"step_rank": rank}) is expected
