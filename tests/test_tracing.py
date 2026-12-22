"""Query pipeline spans: names, nesting and attributes, recorded in memory."""

import logging
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, StatusCode

from stepwise.indexing import get_db_session
from stepwise.indexing.indexer import TEXT_EMB_DIM
from stepwise.logging_config import RequestIDFilter
from stepwise.models import QueryLogDB
from stepwise.retrieval.retriever import _lookup, _write_query_log, query_steps_stream
from stepwise.tracing import current_trace_id, setup_tracing, tracer

R = "stepwise.retrieval.retriever"

_provider = TracerProvider()
_exporter = InMemorySpanExporter()
_provider.add_span_processor(SimpleSpanProcessor(_exporter))
trace.set_tracer_provider(_provider)


@pytest.fixture
def spans():
    _exporter.clear()
    return lambda: {s.name: s for s in _exporter.get_finished_spans()}


def _text_model():
    model = MagicMock()
    model.encode.return_value = np.ones(TEXT_EMB_DIM, dtype=np.float32)
    return model


def _candidates(n=2):
    # Distinct texts, or _dedup_results merges them.
    docs = ["Open the order page.", "Click Refund and confirm the amount."][:n]
    metas = [
        {"step_id": f"s{i}", "tutorial_id": "t1", "step_number": i + 1, "timestamp_start": 0.0}
        for i in range(n)
    ]
    return docs, metas, [0.5] * n


def _cross_encoder(scores):
    ce = MagicMock()
    ce.predict.return_value = np.array(scores)
    return ce


def test_tracing_is_off_by_default():
    assert setup_tracing(FastAPI()) is False


def test_lookup_without_hyde_has_one_child_span_per_stage(spans):
    with (
        patch(f"{R}._get_text_model", return_value=_text_model()),
        patch(f"{R}._relevant_tutorial_ids", return_value=["t1"]),
        patch(f"{R}._search_steps", return_value=_candidates()),
        patch(f"{R}._get_cross_encoder", return_value=_cross_encoder([2.0, -1.0])),
        patch(f"{R}._hypothetical_step") as hyde,
    ):
        docs, *_ = _lookup("q", "lib", None, 5, [], use_hyde=False)

    hyde.assert_not_called()
    got = spans()
    retrieve = got.pop("stepwise.retrieve")
    assert set(got) == {
        "stepwise.embed", "stepwise.prefilter", "stepwise.vector_search", "stepwise.rerank",
    }
    assert all(s.parent.span_id == retrieve.context.span_id for s in got.values())
    assert retrieve.attributes["stepwise.hyde"] is False
    assert retrieve.attributes["stepwise.outcome"] == "answered"
    assert retrieve.attributes["stepwise.steps_returned"] == len(docs) == 2
    assert got["stepwise.prefilter"].attributes["stepwise.prefilter.tutorials"] == 1
    assert got["stepwise.vector_search"].attributes["stepwise.candidates"] == 2
    assert got["stepwise.rerank"].attributes["stepwise.rerank.top_score"] == 2.0


def test_hyde_span_records_the_claude_call(spans):
    response = SimpleNamespace(
        content=[SimpleNamespace(text="Do the thing.")],
        usage=SimpleNamespace(input_tokens=40, output_tokens=12),
    )
    client = MagicMock()
    client.messages.create.return_value = response
    with (
        patch(f"{R}._get_client", return_value=client),
        patch(f"{R}._get_text_model", return_value=_text_model()),
        patch(f"{R}._relevant_tutorial_ids", return_value=None),
        patch(f"{R}._search_steps", return_value=([], [], [])),
    ):
        _lookup("q", "lib", None, 5, [], use_hyde=True)

    got = spans()
    hyde = got["stepwise.hyde"].attributes
    assert hyde["gen_ai.provider.name"] == "anthropic"
    assert (hyde["gen_ai.usage.input_tokens"], hyde["gen_ai.usage.output_tokens"]) == (40, 12)
    assert got["stepwise.retrieve"].attributes["stepwise.outcome"] == "no_candidates"


def test_below_floor_is_named_as_the_outcome(spans):
    with (
        patch(f"{R}._get_text_model", return_value=_text_model()),
        patch(f"{R}._relevant_tutorial_ids", return_value=None),
        patch(f"{R}._search_steps", return_value=_candidates()),
        patch(f"{R}._get_cross_encoder", return_value=_cross_encoder([-9.0, -10.0])),
    ):
        assert _lookup("q", "lib", None, 5, [], use_hyde=False)[0] == []

    assert spans()["stepwise.retrieve"].attributes["stepwise.outcome"] == "below_floor"


def test_failed_rerank_is_recorded_and_search_still_answers(spans):
    broken = MagicMock()
    broken.predict.side_effect = RuntimeError("model gone")
    with (
        patch(f"{R}._get_text_model", return_value=_text_model()),
        patch(f"{R}._relevant_tutorial_ids", return_value=None),
        patch(f"{R}._search_steps", return_value=_candidates()),
        patch(f"{R}._get_cross_encoder", return_value=broken),
    ):
        assert len(_lookup("q", "lib", None, 5, [], use_hyde=False)[0]) == 2

    got = spans()
    assert got["stepwise.rerank"].status.status_code == StatusCode.ERROR
    assert got["stepwise.rerank"].events[0].name == "exception"
    assert got["stepwise.retrieve"].attributes["stepwise.rerank.failed"] is True
    assert got["stepwise.retrieve"].attributes["stepwise.outcome"] == "answered"


def test_streamed_query_spans_hang_off_the_request_span(spans, caplog):
    """The generator is resumed in a fresh context per chunk, as in production."""
    stream = MagicMock()
    stream.__enter__.return_value.text_stream = ["Open ", "Refund."]
    stream.__enter__.return_value.get_final_message.return_value.usage = SimpleNamespace(
        input_tokens=300, output_tokens=7
    )
    client = MagicMock()
    client.messages.stream.return_value = stream

    app = FastAPI()

    @app.post("/query")
    def query():
        return StreamingResponse(query_steps_stream("q", library_id="lib"))

    FastAPIInstrumentor.instrument_app(app, tracer_provider=_provider)
    logged = []  # trace id current when the query log is written, after the last chunk
    with (
        patch(f"{R}._get_client", return_value=client),
        patch(f"{R}._hypothetical_step", return_value=("hypo", None)),
        patch(f"{R}._get_text_model", return_value=_text_model()),
        patch(f"{R}._relevant_tutorial_ids", return_value=None),
        patch(f"{R}._search_steps", return_value=_candidates()),
        patch(f"{R}._get_cross_encoder", return_value=_cross_encoder([2.0, 1.0])),
        patch(f"{R}._fetch_tutorial_info", return_value={}),
        patch(f"{R}._write_query_log", side_effect=lambda *a: logged.append(current_trace_id())),
        caplog.at_level(logging.ERROR, logger="opentelemetry.context"),
    ):
        body = TestClient(app).post("/query").text

    assert "Refund." in body
    assert not caplog.records, "a span was attached in one context and detached in another"
    finished = _exporter.get_finished_spans()
    (server,) = [s for s in finished if s.kind == SpanKind.SERVER]
    got = spans()
    assert {s.context.trace_id for s in finished} == {server.context.trace_id}
    assert got["stepwise.retrieve"].parent.span_id == server.context.span_id
    assert got["stepwise.synthesis"].parent.span_id == server.context.span_id
    assert got["stepwise.synthesis"].attributes["gen_ai.usage.output_tokens"] == 7
    assert logged == [format(server.context.trace_id, "032x")]


def _log_record():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "msg", None, None)
    RequestIDFilter().filter(record)
    return record


def test_log_lines_carry_the_trace_id_or_a_dash():
    assert _log_record().trace_id == "-"
    with tracer.start_as_current_span("request") as span:
        record = _log_record()
    assert record.trace_id == format(span.get_span_context().trace_id, "032x")


def test_query_log_row_and_admin_api_carry_the_trace_id(app_client):
    library = app_client.post("/libraries", json={"name": "traced"}).json()["id"]
    timing = {"ce_scores": {}}
    with tracer.start_as_current_span("request") as span:
        _write_query_log("q", library, None, [], [], [], timing, "a", 1, 2)
    _write_query_log("untraced", library, None, [], [], [], timing, "a", 1, 2)

    expected = format(span.get_span_context().trace_id, "032x")
    with get_db_session() as session:
        rows = session.query(QueryLogDB).filter(QueryLogDB.library_id == library).all()
    assert {r.query_text: r.trace_id for r in rows} == {"q": expected, "untraced": None}
    logs = app_client.get("/admin/query-logs", params={"library_id": library}).json()
    assert {e["query_text"]: e["trace_id"] for e in logs} == {"q": expected, "untraced": None}
    assert {e["trace_url"] for e in logs} == {None}

    # The app's own settings object: test_config reloads stepwise.config.
    with patch("stepwise.api.app.settings.trace_url", "http://localhost:16686/trace/"):
        logs = app_client.get("/admin/query-logs", params={"library_id": library}).json()
    assert {e["query_text"]: e["trace_url"] for e in logs} == {
        "q": f"http://localhost:16686/trace/{expected}", "untraced": None,
    }
