"""Start-up loading of the query models."""

import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from stepwise.ml import registry


@pytest.fixture
def unloaded(monkeypatch):
    monkeypatch.setattr(registry, "_text_encoder", None)
    monkeypatch.setattr(registry, "_cross_encoder", None)


def test_warm_up_loads_both_query_models(unloaded):
    registry.warm_query_models()
    assert registry._text_encoder is not None
    assert registry._cross_encoder is not None


def test_a_query_during_warm_up_waits_instead_of_loading_twice(unloaded):
    def slow_load(_name):
        time.sleep(0.2)
        return MagicMock()

    with patch("sentence_transformers.CrossEncoder", side_effect=slow_load) as load:
        threads = [threading.Thread(target=registry.get_cross_encoder) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert load.call_count == 1


def test_failed_warm_up_is_logged_not_raised(unloaded):
    # Patch the logger: alembic's logging config in conftest disables it for caplog.
    with (
        patch("sentence_transformers.SentenceTransformer", side_effect=OSError("offline")),
        patch.object(registry, "log") as log,
    ):
        registry.warm_query_models()
    log.exception.assert_called_once()
    assert registry._text_encoder is None
