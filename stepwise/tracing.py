"""OpenTelemetry tracing for the API and the query pipeline.

Pipeline code calls ``tracer`` unconditionally. Until ``setup_tracing`` installs
an SDK tracer provider, the OpenTelemetry API hands out no-op spans, so tracing
that is switched off costs almost nothing and needs no ``if`` at the call sites.

Spans never carry the user's question, conversation or answer, only sizes,
scores, counts and model names, so a trace backend never holds user text.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI
from opentelemetry import trace

from stepwise.config import settings

log = logging.getLogger(__name__)

tracer = trace.get_tracer("stepwise")


def setup_tracing(app: FastAPI) -> bool:
    """Export spans over OTLP/HTTP and trace every request, if OTEL_ENABLED is set.

    The exporter reads the standard OTEL_EXPORTER_OTLP_ENDPOINT variable
    (default http://localhost:4318). Returns whether tracing was switched on.
    """
    if not settings.otel_enabled:
        return False

    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": "stepwise-api"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    # Health checks would otherwise fill the trace backend.
    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready")
    log.info("OpenTelemetry tracing on")
    return True


def current_trace_id() -> str | None:
    """The active trace's id as 32 hex digits, or None when nothing is traced."""
    context = trace.get_current_span().get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None


def record_claude_call(span: trace.Span, model: str, usage) -> None:
    """Attach a Claude call's model and token counts, named as in the GenAI conventions."""
    span.set_attribute("gen_ai.provider.name", "anthropic")
    span.set_attribute("gen_ai.request.model", model)
    if usage is not None:
        span.set_attribute("gen_ai.usage.input_tokens", usage.input_tokens)
        span.set_attribute("gen_ai.usage.output_tokens", usage.output_tokens)
