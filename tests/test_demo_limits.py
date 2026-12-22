"""Limits on POST /query in the public demo: per visitor, per day, and the budget."""

import threading
from contextlib import ExitStack
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from fastapi import HTTPException

import stepwise.api.app as app_module
import stepwise.api.public_mode as public_mode
from stepwise.api import demo_limits
from stepwise.indexing import get_db_session
from stepwise.models import DemoUsageDB

NOON = datetime(2026, 12, 22, 12, 0)


@pytest.fixture(autouse=True)
def demo():
    """Public mode on, a fixed clock, and an empty demo_usage table.

    Each module's own settings object is patched: test_config reloads stepwise.config.
    """
    with ExitStack() as stack:
        for module in (app_module, public_mode, demo_limits):
            stack.enter_context(patch.object(module.settings, "public_demo", True))
        stack.enter_context(patch.object(demo_limits, "_now", return_value=NOON))
        _clear()
        yield
        _clear()


def _clear():
    with get_db_session() as session:
        session.query(DemoUsageDB).delete()
        session.commit()


def _add(key, at, cost):
    with get_db_session() as session:
        session.add(DemoUsageDB(id=f"{key}-{at.isoformat()}", client_key=key, created_at=at,
                                reserved_usd=cost, cost_usd=cost))
        session.commit()


def _refusal(key):
    with pytest.raises(HTTPException) as refused:
        demo_limits.reserve(key)
    assert refused.value.status_code == 429
    return refused.value


def test_the_eleventh_question_in_an_hour_is_refused_until_the_first_is_an_hour_old():
    for minute in range(10):
        _add("a", NOON - timedelta(minutes=50 - minute), 0.001)
    refused = _refusal("a")
    assert refused.detail["reason"] == "hour"
    # The oldest question is 50 minutes old, so one frees up in 10 minutes.
    assert refused.headers["Retry-After"] == "600"
    assert "10 minutes" in refused.detail["message"]
    demo_limits.reserve("b")  # other visitors are unaffected


def test_the_thirty_first_question_in_a_day_is_refused():
    for i in range(30):
        _add("a", NOON - timedelta(hours=23) + timedelta(minutes=20 * i), 0.001)
    assert _refusal("a").detail["reason"] == "day"


def test_the_budget_counts_every_visitor_and_resets_at_midnight_utc():
    budget = demo_limits.settings.demo_daily_budget_usd
    _add("yesterday", NOON - timedelta(hours=13), budget)   # 23:00 the day before
    demo_limits.reserve("a")
    _add("b", NOON - timedelta(minutes=1), budget)
    refused = _refusal("c")
    assert refused.detail["reason"] == "budget"
    assert refused.headers["Retry-After"] == str(12 * 3600)


def test_a_question_reserves_the_worst_case_until_it_is_settled():
    reservation = demo_limits.reserve("a")
    with get_db_session() as session:
        row = session.get(DemoUsageDB, reservation)
        assert row.cost_usd is None
        assert float(row.reserved_usd) == pytest.approx(demo_limits.worst_case_cost())
    demo_limits.settle(reservation, 0.0012)
    with get_db_session() as session:
        assert session.get(DemoUsageDB, reservation).cost_usd == Decimal("0.001200")


def test_rows_older_than_two_days_are_deleted():
    _add("old", NOON - timedelta(days=2, minutes=1), 0.001)
    demo_limits.reserve("a")
    with get_db_session() as session:
        assert session.query(DemoUsageDB).filter_by(client_key="old").count() == 0


def test_simultaneous_questions_cannot_overspend_the_budget():
    # Room for exactly 3 worst-case questions; 8 visitors ask at once.
    budget = 3.5 * demo_limits.worst_case_cost()
    results = []
    barrier = threading.Barrier(8)

    def ask(i):
        barrier.wait()
        try:
            demo_limits.reserve(f"visitor-{i}")
            results.append("ok")
        except HTTPException:
            results.append("refused")

    with patch.object(demo_limits.settings, "demo_daily_budget_usd", budget):
        threads = [threading.Thread(target=ask, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert results.count("ok") == 3


def test_long_questions_and_turns_are_refused_and_history_is_trimmed():
    with pytest.raises(HTTPException) as refused:
        demo_limits.check_input("x" * 301, [])
    assert refused.value.status_code == 422
    with pytest.raises(HTTPException):
        demo_limits.check_input("ok", [{"role": "user", "text": "x" * 2_001}])
    history = [{"role": "user", "text": str(i)} for i in range(10)]
    assert [t["text"] for t in demo_limits.check_input("ok", history)] == ["6", "7", "8", "9"]


def test_the_client_ip_header_is_trusted_only_when_the_api_needs_its_key():
    class FakeRequest:
        headers = {"x-client-ip": "203.0.113.7"}
        client = type("C", (), {"host": "10.0.0.2"})()

    with patch.object(demo_limits.settings, "api_key", None):
        untrusted = demo_limits.client_key(FakeRequest())
    with patch.object(demo_limits.settings, "api_key", "k"):
        trusted = demo_limits.client_key(FakeRequest())
    assert untrusted == demo_limits.hashlib.sha256(b"10.0.0.2").hexdigest()
    assert trusted == demo_limits.hashlib.sha256(b"203.0.113.7").hexdigest()


def _fake_stream(*args, **kwargs):
    yield 'data: {"type": "done"}\n\n'
    return 0.0042


def test_the_query_route_reserves_streams_and_settles(app_client):
    with patch.object(app_module, "query_steps_stream", side_effect=_fake_stream):
        response = app_client.post("/query", json={"query": "how do I refund?"})
    assert response.status_code == 200
    with get_db_session() as session:
        (row,) = session.query(DemoUsageDB).all()
    assert row.cost_usd == Decimal("0.004200")

    status = app_client.get("/demo/status").json()
    assert status["questions_left"] == 9


def test_the_query_route_answers_429_with_retry_after_once_a_visitor_is_out(app_client):
    for minute in range(10):
        _add(demo_limits.client_key(_testclient_request()), NOON - timedelta(minutes=minute),
             0.001)
    with patch.object(app_module, "query_steps_stream", side_effect=_fake_stream) as stream:
        response = app_client.post("/query", json={"query": "how do I refund?"})
    assert response.status_code == 429
    assert response.headers["Retry-After"]
    assert response.json()["detail"]["reason"] == "hour"
    stream.assert_not_called()      # no retrieval, no Claude call


def test_the_query_route_refuses_a_long_question_before_reserving(app_client):
    response = app_client.post("/query", json={"query": "x" * 301})
    assert response.status_code == 422
    with get_db_session() as session:
        assert session.query(DemoUsageDB).count() == 0


def test_no_limits_and_no_status_outside_the_public_demo(app_client):
    with ExitStack() as stack:
        for module in (app_module, public_mode, demo_limits):
            stack.enter_context(patch.object(module.settings, "public_demo", False))
        stack.enter_context(
            patch.object(app_module, "query_steps_stream", side_effect=_fake_stream))
        assert app_client.post("/query", json={"query": "x" * 301}).status_code == 200
        assert app_client.get("/demo/status").status_code == 404
    with get_db_session() as session:
        assert session.query(DemoUsageDB).count() == 0


def _testclient_request():
    """What client_key sees for Starlette's TestClient (host 'testclient')."""
    class R:
        headers = {}
        client = type("C", (), {"host": "testclient"})()
    return R()
