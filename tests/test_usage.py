"""Claude usage and cost, per query."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from stepwise.config import settings
from stepwise.indexing import get_db_session
from stepwise.indexing.indexer import TEXT_EMB_DIM
from stepwise.models import QueryLogDB
from stepwise.pricing import PRICES, cost_usd
from stepwise.retrieval.retriever import query_steps

R = "stepwise.retrieval.retriever"


def test_cost_of_a_haiku_4_5_call():
    # $1 per million input tokens, $5 per million output tokens.
    assert cost_usd("claude-haiku-4-5", 1000, 200) == pytest.approx(0.002)


def test_an_unknown_model_costs_at_least_as_much_as_any_known_one():
    unknown = cost_usd("claude-not-yet-priced", 1000, 1000)
    assert all(unknown >= cost_usd(m, 1000, 1000) for m in PRICES)


def test_the_configured_query_models_are_priced():
    assert settings.hyde_model in PRICES
    assert settings.synthesis_model in PRICES


def _response(text, input_tokens, output_tokens):
    return SimpleNamespace(
        content=[SimpleNamespace(text=text)],
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


def test_a_query_log_stores_the_tokens_and_cost_of_both_claude_calls(app_client):
    library = app_client.post("/libraries", json={"name": "usage"}).json()["id"]
    client = MagicMock()
    client.messages.create.side_effect = [
        _response("Open Billing and click Refund.", 40, 12),   # HyDE
        _response("Click Refund.", 300, 50),                   # the answer
    ]
    model = MagicMock()
    model.encode.return_value = np.ones(TEXT_EMB_DIM, dtype=np.float32)
    ce = MagicMock()
    ce.predict.return_value = np.array([2.0])
    meta = {"step_id": "s1", "tutorial_id": "t1", "step_number": 1, "timestamp_start": 0.0}
    with (
        patch(f"{R}._get_client", return_value=client),
        patch(f"{R}._get_text_model", return_value=model),
        patch(f"{R}._relevant_tutorial_ids", return_value=None),
        patch(f"{R}._search_steps", return_value=(["Click Refund."], [meta], [0.5])),
        patch(f"{R}._get_cross_encoder", return_value=ce),
        patch(f"{R}._fetch_tutorial_info", return_value={}),
    ):
        query_steps("how do I refund?", library_id=library)

    with get_db_session() as session:
        row = session.query(QueryLogDB).filter(QueryLogDB.library_id == library).one()
    assert (row.input_tokens, row.output_tokens) == (340, 62)
    expected = cost_usd(settings.hyde_model, 40, 12) + cost_usd(settings.synthesis_model, 300, 50)
    assert row.cost_usd == Decimal(str(round(expected, 6)))

    logged = app_client.get("/admin/query-logs", params={"library_id": library}).json()[0]
    assert logged["cost_usd"] == pytest.approx(expected)
