# Reference

The API, configuration and operational detail behind the [README](../README.md).

## API reference

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/ingest` | Ingest a YouTube URL |
| `POST` | `/ingest/drive` | Ingest a Google Drive recording |
| `POST` | `/ingest/notion` | Ingest a Notion page (full block-tree parser) |
| `POST` | `/ingest/images` | Ingest screenshots / a ZIP |
| `POST` | `/query` | Ask a question — streamed SSE answer + steps |
| `POST` | `/query/sync` | Same as `/query` but returns JSON `{answer, steps}` (eval, Zendesk) |
| `GET` | `/tutorials` · `/tutorials/{id}` | Browse the library |
| `GET` `POST` | `/libraries` | List / create libraries (workspaces) |
| `POST` | `/watchers` · `POST /watchers/poll` | Manage & poll auto-ingestion sources |
| `GET` | `/gaps?force=true` | Detect coverage gaps from query logs |
| `GET` | `/admin/query-logs` · `/admin/stats` | Retrieval telemetry |
| `GET` | `/eval/runs` · `/eval/runs/{id}` | Saved eval runs, newest first; one run with every case |
| `GET` | `/admin/consistency` | Steps without vectors, centroids without step vectors (see below) |
| `GET` | `/jobs` · `/jobs/{id}` | Background ingestion job status; the detail view adds source metadata, `started_at`, a `retryable` flag, and an `events` log of each stage |
| `POST` | `/jobs/{id}/retry` | Re-run a failed/cancelled job — supported only for YouTube jobs whose input is re-fetchable |
| `POST` | `/jobs/{id}/cancel` | Cancel a job — pending jobs stop immediately; a running job is marked cancelled and stops at its next stage boundary (in-flight work isn't force-killed) |
| `GET` | `/health` | Liveness — always cheap, no dependency checks |
| `GET` | `/ready` | Readiness — verifies Postgres answers (no ML models); `503` when it doesn't |

Full interactive schema at **`/docs`** when the API is running.

Every ingest / query / watcher / gaps / admin / tutorial endpoint accepts a `library_id` (POST body field or `?library_id=` query param). It defaults to the built-in `local` library, so single-library setups need no changes. See **[Libraries (workspaces)](#libraries-workspaces)**.

`/health` and `/ready` are the probe endpoints for an orchestrator (Docker healthcheck, Kubernetes liveness/readiness, Railway). Both are exempt from `API_KEY` auth. Use `/health` for liveness (does the process respond) and `/ready` for readiness (can it actually serve traffic) — `/ready` returns a per-check breakdown, e.g. `{"status":"ready","checks":{"db":"ok"}}`.

### Vector consistency check

Step vectors and per-tutorial centroids live in Postgres (pgvector) on the rows they belong to. The consistency check reports rows that retrieval can't use:

- **`tutorials_missing_vectors`** — tutorials with steps that have no embedding (search can't return them)
- **`stale_centroids`** — tutorials with a centroid but no step embeddings behind it

Run it from the CLI:

```bash
stepwise check
```

Exit code `0` and a green ✓ mean every step is searchable; a non-zero exit lists every inconsistency. The same report is available as JSON at `GET /admin/consistency` (`{"ok": true, ...}` when clean).

---

## Libraries (workspaces)

A **library** (called a *workspace* in the UI) is an isolation boundary for a corpus. Steps in one library are never retrieved by a query scoped to another — so a Stripe corpus, a Claude corpus, a demo corpus, and a user's own uploads don't pollute each other's answers.

**Local single-library mode (default).** Do nothing and everything lands in the built-in `local` library: tutorials, steps, jobs, watchers, query logs, and feedback all belong to it, and queries search it. This is the zero-config path and behaves exactly as before.

**Multi-library scoping.** Create additional libraries and tag reads/writes with a `library_id`:

```bash
# Create a library
curl -sX POST localhost:8000/libraries -H 'content-type: application/json' \
  -d '{"name":"Stripe"}'          # → {"id":"<uuid>","name":"Stripe"}

# Ingest into it, then query only it
curl -sX POST localhost:8000/ingest -H 'content-type: application/json' \
  -d '{"url":"https://youtu.be/...","library_id":"<uuid>"}'
curl -sX POST localhost:8000/query/sync -H 'content-type: application/json' \
  -d '{"query":"how do I issue a refund?","library_id":"<uuid>"}'

# Build a whole corpus into a named library
python scripts/ingest_corpus.py --library <uuid>
```

- **Model.** A `libraries` row (`id`, `name`, `created_at`); every tutorial / step / job / watcher / query-log / feedback row carries a `library_id`. Retrieval (both the tutorial pre-filter and the step search) is confined to it.
- **Web UI.** The workspace picker at the bottom of the sidebar switches the active library; the library, ingestion and questions all follow it. The choice is remembered in the browser.
- **Upgrading an existing install.** Installs still on SQLite: see [Upgrading from SQLite](#upgrading-from-sqlite), which copies rows into `local` when they predate libraries. Vectors move with the rows: see the same section.
- **Out of scope (for now).** Auth / per-library access control, deleting or renaming libraries, and moving tutorials between libraries.

---

## Watch sources & gap detection

The endgame is a system that tells you *what to record next* and ingests it the moment it appears.

```
   ┌──────────────────────────────────────────────────────────┐
   │                                                            │
   │   Users ask questions  ──→  Gap detection clusters the    │
   │                             ones the library can't answer │
   │                                      │                     │
   │                                      ▼                     │
   │   New video appears   ◄──  "Record a tutorial on X"       │
   │   in watched source         (suggested title + search     │
   │        │                     terms surfaced at /gaps)      │
   │        ▼                                                   │
   │   Auto-ingested  ──────────────────→ Gap closed           │
   │                                                            │
   └──────────────────────────────────────────────────────────┘
```

- **Watchers** (`/watchers`) track YouTube channels (via public RSS — no API key), Drive folders (modified-time diff), and Notion databases (last-edited filter). A built-in APScheduler job polls every active source on an interval (default 30 min) and auto-queues anything new — no external cron required. `POST /watchers/poll` triggers an immediate check.
- **Gaps** (`/gaps`) embeds poorly-served queries, clusters them by cosine similarity, and asks Claude to name each gap with a suggested tutorial title and YouTube search terms.

---

## Configuration

Set via `.env` (see [`.env.example`](../.env.example)):

| Variable | Default | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | *(required)* | Claude API key |
| `STRUCTURING_MODEL` | `claude-haiku-4-5` | Step extraction (high volume) |
| `HYDE_MODEL` | `claude-haiku-4-5` | HyDE hypothetical-answer generation |
| `SYNTHESIS_MODEL` | `claude-haiku-4-5` | Streamed answer synthesis |
| `CONSOLIDATION_MODEL` | `claude-sonnet-5` | Step consolidation (judgment) |
| `FRAME_INTERVAL_SECONDS` | `5` | Frame sampling interval |
| `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | Text embedding model |
| `DRIVE_TOKEN_PATH` | `./data/drive_token.json` | Google Drive OAuth token |
| `WATCHER_POLL_ENABLED` | `true` | Run the auto-ingestion scheduler in-process |
| `WATCHER_POLL_INTERVAL_MINUTES` | `30` | How often watched sources are polled |
| `API_KEY` | *(unset)* | When set, require `X-API-Key` or `Authorization: Bearer` on all routes except `/health`, `/ready`, and `/docs` |
| `CORS_ORIGINS` | `*` | Comma-separated allowed origins, or `*` for local dev |
| `PUBLIC_DEMO` | `false` | Read-only public demo: the API serves only the routes listed in [`stepwise/api/public_mode.py`](../stepwise/api/public_mode.py) and answers `403` to the rest |
| `DEMO_PER_HOUR`, `DEMO_PER_DAY` | `10`, `30` | Public demo: questions per visitor, counted by a hash of their IP address. Over the limit, `/query` answers `429` with `Retry-After` |
| `DEMO_DAILY_BUDGET_USD` | `0.50` | Public demo: what all visitors' Claude calls may cost per UTC day. Each question reserves its worst case before calling Claude ([`stepwise/api/demo_limits.py`](../stepwise/api/demo_limits.py)) |
| `DEMO_MAX_QUERY_CHARS` | `300` | Public demo: longest question accepted; conversation history is cut to the last 4 turns |
| `OTEL_ENABLED` | `false` | Send OpenTelemetry traces to `OTEL_EXPORTER_OTLP_ENDPOINT` (see [observability.md](observability.md)) |
| `TRACE_URL` | *(unset)* | Trace viewer address the admin page appends a trace ID to, e.g. `http://localhost:16686/trace/` |

When `API_KEY` is set, the **API**, **web BFF** (`API_KEY` in the Next.js server env — forwarded automatically via `web/lib/backend.ts`), **Zendesk sidebar** (optional `api_key` app setting), and scripts must include the key in requests. Leave it unset for local development.

### Production checklist

Beyond a demo, set these before exposing the API:

- **`API_KEY` — required.** Generate a strong random value (e.g. `openssl rand -hex 32`) and set it on the API and every caller (web BFF, Zendesk, scripts). Without it the API is fully open.
- **`CORS_ORIGINS` — set explicit origins.** Never ship `*` in production. List your real frontend origin(s), e.g. `CORS_ORIGINS="https://app.example.com"`. A wildcard combined with `API_KEY` is flagged with a warning at startup.
- **Back up Postgres and the data volume together.** Postgres holds tutorials, steps, jobs, feedback and query logs: use `pg_dump` or your provider's snapshots. Step vectors and tutorial centroids are columns in Postgres, so the dump includes them. `DATA_DIR` (default `./data`) holds `frames/`, which `/admin/reindex` re-embeds from.
- **Model download & cache.** On first run the embedding/CLIP models (`EMBEDDING_MODEL`, ~100–500 MB) download from Hugging Face into the HF cache (`~/.cache/huggingface`, or `HF_HOME` if set). This is a one-time cost per environment but happens lazily on the first ingest/query, adding startup latency and requiring outbound network access. For reproducible/offline deploys, pre-warm the cache during image build or mount a persistent cache volume so pods don't re-download on every restart. `/ready` deliberately does **not** load these models, so it stays fast even before the cache is warm.
- **Probes & observability.** Point liveness at `/health` and readiness at `/ready`. Every request is logged with a request ID (`X-Request-ID`, generated if the client doesn't send one) and echoed back on the response; background job failures are logged with their job ID, so a failed ingest can be traced from `/jobs/{id}` to the logs.

### Upgrading from SQLite

Earlier versions kept relational data in `data/stepwise.db` and vectors in
`data/chroma/`. To move an install to Postgres, migrate an empty database, copy
the rows across, then copy the vectors into their columns:

```bash
alembic upgrade head
python scripts/sqlite_to_postgres.py data/stepwise.db
pip install chromadb   # no longer a dependency; needed for this one copy
python scripts/chroma_to_pgvector.py data/chroma
stepwise check         # every step should have a vector
```

The vectors are copied as stored rather than re-embedded, so nothing depends on
frame paths resolving where you run it. `/admin/reindex` is the alternative when
the frames are present at their recorded paths.

The copy runs in one transaction and refuses a database that already has
tutorials. Back up `data/` first.

### Choosing Claude models

Every Claude model ID lives in [`stepwise/config.py`](../stepwise/config.py) — none are hard-coded in the pipeline. Each stage has its own setting so you can trade cost against quality independently:

- **`STRUCTURING_MODEL`** — high-volume step extraction; a fast, cheap model (Haiku) is the sweet spot.
- **`HYDE_MODEL`** — generates a hypothetical answer to steer retrieval; latency-sensitive, so a fast model works well.
- **`SYNTHESIS_MODEL`** — writes the final streamed answer; also fast by default.
- **`CONSOLIDATION_MODEL`** — merges and cleans extracted steps, where judgment matters most; a stronger model (Sonnet) is worth the cost.

**Model IDs change over time.** The defaults pin the models this project was built against — before changing them, check Anthropic's model overview for the current recommended IDs and pricing:

**https://platform.claude.com/docs/en/about-claude/models/overview**

At the time of writing, the current model IDs are `claude-opus-5`, `claude-sonnet-5`, and `claude-haiku-4-5` — note that these carry no date suffix. Override any stage via its environment variable (see [`.env.example`](../.env.example)) — for example, `CONSOLIDATION_MODEL=claude-opus-5` to use a more capable model for consolidation.
