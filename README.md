<div align="center">

# Stepwise

### Turn tutorial videos into a knowledge base that answers questions with the exact step — and the screenshot to prove it.

Stepwise ingests YouTube videos, Google Drive recordings, Notion docs, and screenshots, then uses Claude to decompose them into structured, timestamped, **visually-grounded steps**. Ask a question in plain English and get a cited answer that links back to the precise moment in the source video.

<br/>

[![CI](https://github.com/Padraigobrien08/Stepwise/actions/workflows/ci.yml/badge.svg)](https://github.com/Padraigobrien08/Stepwise/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-Haiku%20%2B%20Sonnet-D97757?logo=anthropic&logoColor=white)
![pgvector](https://img.shields.io/badge/pgvector-vectors-336791)
![License](https://img.shields.io/badge/license-MIT-blue)

<br/>

[![Stepwise — a cited, step-by-step answer with the screenshot to prove it](docs/assets/answer-cited-steps.png)](docs/demo.md)

**[▶ See the 60-second demo walkthrough →](docs/demo.md)**

</div>

---

## The problem

Support and onboarding knowledge is trapped in **video**. A 30-minute screencast might contain the one answer a user needs at the 14:32 mark — but nobody can search it, cite it, or surface it inside a support ticket. Transcripts alone aren't enough: half the information in a UI tutorial is *on the screen*, not in the narration ("click **here**, then toggle **this**").

**Stepwise makes video as searchable as documentation** — without throwing away the visual half of the signal.

```
┌─────────────┐    ┌──────────────┐    ┌─────────────┐    ┌──────────────┐
│   YouTube    │    │  Transcript   │    │   Claude     │    │  "How do I    │
│   Drive      │ →  │  + Frames     │ →  │  structures  │ →  │   issue a     │
│   Notion     │    │  (multimodal) │    │  into steps  │    │   refund?"    │
│   Screenshots│    │               │    │              │    │   ↳ Step 4 @  │
└─────────────┘    └──────────────┘    └─────────────┘    │     2:14 📸   │
                                                            └──────────────┘
```

---

## What makes it interesting

| | |
|---|---|
| 🎥 **Multimodal structuring** | Claude reads transcript + screenshots at ingest time. Steps are indexed as fused **text + CLIP-image** vectors (896-dim); retrieval is **text-first** over visually enriched descriptions. |
| 🧠 **HyDE retrieval** | Embeds a hypothetical *answer* instead of the question — closing the question↔instruction vocabulary gap. ([deep dive →](docs/hyde.md)) |
| 🔁 **Auto-ingestion** | Watch a YouTube channel, Drive folder, or Notion database. New content is detected and ingested automatically — reactive becomes proactive. |
| 🔍 **Gap detection** | Clusters queries the library *couldn't* answer well, names each gap with Claude, and suggests exactly what tutorial to record next. |
| 💸 **Cost-engineered** | Haiku for high-volume extraction, scene-change frame dedup, and prompt caching cut the expensive ingestion path by a large margin — without dropping the visual modality. |
| 🎫 **Zendesk sidebar prototype** | A Zendesk App Framework sidebar (manifest + iframe into the Stepwise UI) surfaces relevant steps on the active ticket and inserts a cited, timestamped link into the reply with one click. |

---

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        YT[YouTube]
        GD[Google Drive]
        NO[Notion]
        IMG[Screenshots]
    end

    subgraph Ingestion
        DL[yt-dlp / Drive API]
        WH[Whisper / captions]
        FF[ffmpeg frames]
        DEDUP[scene-change<br/>frame dedup]
    end

    subgraph Structuring
        AL[Semantic<br/>alignment]
        CL[Claude Haiku<br/>step extraction]
        CON[Consolidate +<br/>trivial filter]
    end

    subgraph Index
        EMB[Text + CLIP<br/>fused index vectors]
        PG[(Postgres<br/>+ pgvector)]
    end

    subgraph Retrieval
        HYDE[HyDE text embed]
        PF[Tutorial<br/>pre-filter]
        CE[Cross-encoder<br/>re-rank]
        SYN[Claude synthesis<br/>streamed SSE]
    end

    Sources --> Ingestion --> Structuring --> Index
    Q[User query] --> HYDE --> PF --> PG --> CE --> SYN --> A[Cited answer<br/>+ timestamps + frames]
```

---

## The ingestion pipeline

Every source — a YouTube URL, a Drive `.mp4`, a Notion page, a folder of PNGs — is normalised into the **same artifact shape** (`transcript[]` + `frames[]`) and then run through one shared pipeline:

```
download ─→ transcribe ─→ extract frames ─→ dedup frames ─→ align segments
                                                                  │
   index ◄─ filter trivial ◄─ consolidate ◄─ Claude extracts steps
```

1. **Download & transcribe** — captions when available, Whisper fallback when not. Notion skips this entirely (text-first, no video).
2. **Frame extraction** — `ffmpeg` samples a frame every N seconds.
3. **Scene-change dedup** — a 32×32 grayscale diff drops near-identical consecutive frames *before* they ever reach Claude. A presenter talking to camera for 30 seconds collapses from 6 frames to 1.
4. **Semantic alignment** — transcript is chunked on sentence boundaries, with window size that **scales to video length** (fine-grained for shorts, coarse for hour-long talks).
5. **Claude structuring** — each segment (transcript + up to 2 frames) becomes typed steps via tool-use: `{title, description, action_type, confidence}`. When there's no transcript, Claude reads the steps straight off the screenshots.
6. **Consolidate & filter** — merge fragments toward ~1 step/minute, drop intros, outros, and "like & subscribe" filler.

---

## The retrieval pipeline

```
query ─→ HyDE ─→ text embed (384-d) ─→ tutorial pre-filter ─→ vector search ─→ cross-encoder ─→ dedup ─→ synthesize
        (Haiku)              (896-d fused query vector)      (centroid gate)        (pgvector)      (MiniLM rerank)         (Haiku, streamed)
```

- **HyDE** — Claude writes a hypothetical answer-shaped step; *that* gets embedded, not the raw question. Conversation history is included so follow-ups like *"how do I undo that?"* resolve correctly. ([why this works →](docs/hyde.md))
- **Text-first retrieval** — queries compare HyDE text with the **text half** of each step's vector (no CLIP at query time). Visual context enters search through Claude-extracted step descriptions; screenshots are returned as evidence, not used for image-to-image matching. See [docs/hyde.md](docs/hyde.md) for the full embedding scheme.
- **Tutorial pre-filter** — a per-tutorial **centroid** index gates the search: if one tutorial is clearly relevant, search is scoped to it; otherwise it falls back to the full corpus.
- **Cross-encoder re-rank** — `ms-marco-MiniLM` re-scores the top candidates for precision the bi-encoder can't reach alone.
- **Near-duplicate suppression** — steps ≥85% textually similar collapse to the best-ranked copy.
- **Streaming synthesis** — the answer streams token-by-token over SSE, grounded **only** in retrieved steps, with each step carrying its timestamp and frame.

Every query is logged with full telemetry (latencies, distances, cross-encoder scores) — which is exactly what powers **gap detection**.

---

## 💸 Cost engineering

Ingestion is the expensive path — it's where the multimodal LLM calls happen. Three levers cut that cost hard while **keeping** the visual modality intact:

| Lever | What it does | Why it's free quality |
|---|---|---|
| **Haiku for extraction** | Step extraction is a fixed-schema tool-use task. Haiku does it as well as Sonnet, at roughly an order of magnitude lower cost per token. | Sonnet is reserved for consolidation, where judgment matters most; extraction, HyDE, and synthesis run on Haiku. |
| **Scene-change frame dedup** | Drops near-identical frames before they're encoded as base64 and sent to Claude — often **40–60%** fewer image tokens on screencast content. | Identical frames carry zero new visual information. |
| **Prompt caching** | The structuring system prompt is marked `cache_control: ephemeral` — served from cache on every segment after the first. | Same prompt, every call. Pure win. |

The design principle: **cut tokens, not modalities.** A transcript-only system would be cheaper still — but it would lose half the information in a UI tutorial.

---

## Tech stack

| Layer | Choice |
|---|---|
| **API** | FastAPI · async background jobs · SSE streaming |
| **LLM** | Claude (Haiku for volume, Sonnet for judgment) via tool-use |
| **Embeddings** | `all-MiniLM-L6-v2` (384-dim text) + `clip-ViT-B-32` (512-dim image at index time) → 896-dim fused; queries compare with the text half |
| **Vector store** | pgvector: `vector(896)` columns on steps and tutorials (centroids), exact search |
| **Relational** | Postgres via SQLAlchemy, schema managed by Alembic migrations (tutorials, steps, jobs, query logs, watchers, feedback) |
| **Re-ranking** | `cross-encoder/ms-marco-MiniLM-L-6-v2` |
| **Media** | yt-dlp · Whisper · ffmpeg · Pillow |
| **Web** | Next.js 16 · React 19 · Tailwind v4 · shadcn |
| **Integrations** | Google Drive API · Notion API · Zendesk App Framework |
| **Deploy** | Docker Compose · Railway |

---

## Quickstart

### 🚀 Try the demo — no API key (under 2 minutes)

Kick the tires with zero setup. This runs only the web app against pre-baked
fixtures — **no Anthropic key, no YouTube/Whisper, no model downloads.**

```bash
docker compose -f docker-compose.demo.yml up --build
# open http://localhost:3000 and click one of the three sample questions
```

You'll get cited, step-by-step answers with screenshots — the real UI, on canned
data (clearly marked with a **DEMO MODE** banner). Fixtures live in [`demo/`](demo/);
what you can't do is add your own videos. When you're ready for the real thing,
use the full stack below.

### Docker (recommended)

```bash
cp .env.example .env          # add your ANTHROPIC_API_KEY
docker compose up --build
```

- API → http://localhost:8000 (`/docs` for interactive OpenAPI)
- Web → http://localhost:3000

### Local

```bash
# Database (Postgres in Docker; or point DATABASE_URL at your own)
docker compose up -d db

# Backend
python -m venv venv && source venv/bin/activate
pip install -e .
echo "ANTHROPIC_API_KEY=sk-ant-..." > .env
alembic upgrade head
uvicorn stepwise.api.app:app --reload

# Frontend (separate terminal)
cd web && npm install && npm run dev
```

> **Prerequisites:** `ffmpeg` and `yt-dlp` on your PATH for video ingestion.

### Try it from the CLI

```bash
stepwise ingest "https://www.youtube.com/watch?v=..."
stepwise query "how do I configure an API key?"
```

---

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
- **Web UI.** A **Workspace** selector in the header switches the active library; the Library panel, ingestion, and queries all follow it. The choice is remembered in the browser.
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

Set via `.env` (see [`.env.example`](.env.example)):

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
| `PUBLIC_DEMO` | `false` | Read-only public demo: the API serves only the routes listed in [`stepwise/api/public_mode.py`](stepwise/api/public_mode.py) and answers `403` to the rest |
| `DEMO_PER_HOUR`, `DEMO_PER_DAY` | `10`, `30` | Public demo: questions per visitor, counted by a hash of their IP address. Over the limit, `/query` answers `429` with `Retry-After` |
| `DEMO_DAILY_BUDGET_USD` | `0.50` | Public demo: what all visitors' Claude calls may cost per UTC day. Each question reserves its worst case before calling Claude ([`stepwise/api/demo_limits.py`](stepwise/api/demo_limits.py)) |
| `DEMO_MAX_QUERY_CHARS` | `300` | Public demo: longest question accepted; conversation history is cut to the last 4 turns |
| `OTEL_ENABLED` | `false` | Send OpenTelemetry traces to `OTEL_EXPORTER_OTLP_ENDPOINT` (see [docs/observability.md](docs/observability.md)) |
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

Every Claude model ID lives in [`stepwise/config.py`](stepwise/config.py) — none are hard-coded in the pipeline. Each stage has its own setting so you can trade cost against quality independently:

- **`STRUCTURING_MODEL`** — high-volume step extraction; a fast, cheap model (Haiku) is the sweet spot.
- **`HYDE_MODEL`** — generates a hypothetical answer to steer retrieval; latency-sensitive, so a fast model works well.
- **`SYNTHESIS_MODEL`** — writes the final streamed answer; also fast by default.
- **`CONSOLIDATION_MODEL`** — merges and cleans extracted steps, where judgment matters most; a stronger model (Sonnet) is worth the cost.

**Model IDs change over time.** The defaults pin the models this project was built against — before changing them, check Anthropic's model overview for the current recommended IDs and pricing:

**https://platform.claude.com/docs/en/about-claude/models/overview**

At the time of writing, the current model IDs are `claude-opus-5`, `claude-sonnet-5`, and `claude-haiku-4-5` — note that these carry no date suffix. Override any stage via its environment variable (see [`.env.example`](.env.example)) — for example, `CONSOLIDATION_MODEL=claude-opus-5` to use a more capable model for consolidation.

---

## Repository layout

```
stepwise/
├── api/            FastAPI app — ingestion, query, watchers, gaps, admin
├── ingestion/      youtube · drive · notion · images · watcher · frame dedup
├── alignment/      duration-aware transcript segmentation
├── structuring/    Claude step extraction · consolidation · trivial filter
├── indexing/       fused text+CLIP embeddings · pgvector · duplicate detection
├── retrieval/      HyDE · pre-filter · cross-encoder · streaming synthesis
└── analysis/       query-log gap detection

web/                Next.js dashboard (chat, library, watchers, gaps, admin)
zendesk-app/        Zendesk sidebar integration
scripts/            eval harness · corpus ingestion · Drive auth setup
docs/               HyDE explainer
```

---

## Evaluation

A 56-query harness ([`scripts/run_eval.py`](scripts/run_eval.py)) replays realistic Stripe support questions against the tutorial corpus and scores each result against ground-truth targets. It reports **separate metrics** rather than one blended number — a no-answer win on an uncovered query is not the same as retrieving the right step. The rows below come from **two different runs** (a live full-index run and a pinned A/B benchmark), so read them as such:

| Run · metric | Scored over | Result |
|---|---|---|
| **Full index · strict pass** *(lead number)* | the original 25 queries | **52%** (13/25) · 76% incl. partial |
| A/B benchmark · answerable pass rate | 17 *covered* queries | 82% (14/17) |
| A/B benchmark · no-answer calibration | 8 *uncovered* queries | 75% (up from 12%) |

Strict pass (2026-07-06, 11-tutorial index) sits below the 70% target, and the gap is **corpus coverage, not ranking**: webhooks, getting-started, and integration score 100%, while misses cluster on topics the tutorials don't cover (refunds, disputes, payout timing). The A/B benchmark pins the HyDE hypothetical and candidate set, then swaps only post-processing, so its delta reflects the retrieval-quality tuning rather than run-to-run variance. Both predate a label correction to four queries ([details](docs/evaluation.md#before--after-full-index)).

```bash
python scripts/run_eval.py --self-check              # offline smoke check
python scripts/run_eval.py --in-process              # full index
python scripts/run_eval.py --in-process --clean-corpus  # intended corpus only
```

See [docs/evaluation.md](docs/evaluation.md) for the full rubric, target, sample output, and how to run the eval safely (including which external services and API keys it needs).

---

## Design philosophy

> **Cut tokens, not modalities.** The cheapest system would read transcripts and stop there. Stepwise keeps the visual signal during **multimodal structuring** — Claude reads screenshots when extracting steps — and returns frame evidence with answers. Query-time search is text-first over those visually enriched descriptions.

---

<div align="center">
<sub>Built with FastAPI, Next.js, Postgres + pgvector, and Claude.</sub>
</div>
