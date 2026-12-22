# Tracing

Stepwise can send an OpenTelemetry trace for every API request. A trace shows
how long each stage of a query took, why it returned what it did, and what the
Claude calls used. Tracing is off by default.

## Switch it on

With Docker, add the tracing overlay. It starts Jaeger and sets the variables
below for the API:

```bash
docker compose -f docker-compose.yml -f docker-compose.tracing.yml up
open http://localhost:16686   # service: stepwise-api
```

Without Docker, start Jaeger (the overlay maps its port 4318 to the host) and set:

| Variable | Value |
|---|---|
| `OTEL_ENABLED` | `true` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://localhost:4318` (the default) |

Any OTLP/HTTP backend works in place of Jaeger, for example Grafana Tempo or
Honeycomb. The standard `OTEL_*` exporter variables apply.

If the backend is down, spans are dropped and an export error is logged. Requests
carry on as normal.

## What a query trace contains

Each request gets a server span from the FastAPI instrumentation
(`/health` and `/ready` are not traced). Under it:

| Span | Covers | Attributes |
|---|---|---|
| `stepwise.retrieve` | The whole search, `_lookup` | `stepwise.hyde`, `stepwise.within_cutoff`, `stepwise.outcome`, `stepwise.steps_returned`, `stepwise.rerank.failed` |
| `stepwise.hyde` | The Claude call that writes a made-up step | `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` |
| `stepwise.embed` | Embedding the HyDE text (or the question) | |
| `stepwise.prefilter` | Choosing which tutorials to search | `stepwise.prefilter.tutorials` (0 = search all) |
| `stepwise.vector_search` | The pgvector query | `stepwise.candidates` |
| `stepwise.rerank` | Scoring candidates with the cross-encoder | `stepwise.rerank.top_score`, `stepwise.rerank.kept` |
| `stepwise.synthesis` | The Claude call that writes the answer | as for `stepwise.hyde` |

`stepwise.outcome` says how the search ended:

| Value | Meaning |
|---|---|
| `no_candidates` | The library has no steps to search |
| `past_cutoff` | Every candidate was further than `MAX_DISTANCE` |
| `below_floor` | The best re-ranker score was under `MIN_CE_SCORE` |
| `answered` | Steps were returned |

The first three are the ways a question gets no answer, so a trace tells you
which gate rejected it.

Spans never contain the question, the conversation, the steps or the answer.
They hold only counts, scores, timings and model names, so the trace backend
holds no user text.

## From a log line or a bad answer to its trace

Every log line carries the request's trace ID next to its request ID, or `-`
when the request isn't traced:

```
INFO [stepwise.api.middleware] [req:71306c24-… trace:7e3a9eb0805f4988f12b0419ad464335] GET /libraries -> 200
```

Each row in `query_logs` stores the trace its query ran in (`trace_id`, empty
for rows written with tracing off). `/admin/query-logs` returns it, and the
admin page shows it in a query's details. Set `TRACE_URL` to your trace
viewer's address and the ID becomes a link, for Jaeger
`http://localhost:16686/trace/`. The backend builds the link at request time,
so changing the address needs no rebuild of the web app.

## Reading a trace: the first query is slow

The embedding model and the re-ranker used to load on first use. On an Apple
M4, the first traced query took 8.6 s, of which `stepwise.embed` took 5.1 s and
`stepwise.rerank` 3.3 s. Once both were loaded, queries took 25 to 45 ms, so
every new deployment made its first user wait several seconds.

The API now loads both models in a background thread when it starts
(`warm_query_models` in `stepwise/ml/registry.py`). Measured the same way, the
app started in 0.08 s, `/health` answered in 2 ms while the models loaded, the
warm-up took 8.3 s, and the first query took 128 ms. A query that arrives
during the warm-up waits for it rather than loading a second copy.

Most of those 8.3 s are not loading from disk. With the models already cached,
the Hugging Face library still makes about 60 requests to huggingface.co to
check for newer files. Setting `HF_HUB_OFFLINE=1`, or putting the models in the
image, would remove that, along with the need for network access at start-up.
`/health` and `/ready` don't wait for the warm-up.

## How it works

`stepwise/tracing.py` sets up the SDK only when `OTEL_ENABLED` is true. Until
then the OpenTelemetry API returns spans that do nothing, so the pipeline code
calls `tracer` without checking whether tracing is on.

`query_steps_stream` is a generator, and the server resumes it in a fresh
context for each chunk it sends. A span made current in one chunk can't be
detached in another, so the synthesis span is started with `start_span`, not
made current, and ended in a `finally` (which also runs when the client
disconnects). `tests/test_tracing.py` streams a query through an instrumented
app and fails if OpenTelemetry reports a failed detach.
