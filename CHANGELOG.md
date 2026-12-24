# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- The retrieval eval reports step retrieval: whether a step that answers the
  question came back, not just a step from the right tutorial. Each answerable
  question lists its answering steps (`expected_steps`); the metric is reported but
  doesn't gate CI yet.

- Chat answers carry source numbers after their claims. Each number is a step
  shown under the answer, and clicking it opens that step. Numbers that match
  no step are dropped, and "Copy answer" and follow-up questions leave them
  out. The Zendesk app's answers are unchanged.

- Query results carry each step's `title`, `description` and `timestamp_end`,
  and its tutorial's `tutorial_step_count` and `tutorial_length_s` (the last
  step's end time, `null` without video), for the chat page's video strips.
  Fields are only added; `text` and `timestamp_start` are unchanged.

- Eval runs are saved to Postgres (migration `0003`). `scripts/run_eval.py`
  stores each auto-scored run with its metrics, config, git sha and the queries
  file's sha256, plus one row per query; `--no-save` skips it. `GET /eval/runs`
  and `GET /eval/runs/{id}` read them back.

- The retrieval eval can run without Claude or ingestion: `scripts/eval_corpus.py
  load` fills an empty database from a committed corpus, and `run_eval.py
  --in-process --no-hyde` embeds each query as is.

- `scripts/compare_eval.py` compares the latest eval run with the committed
  `scripts/eval_baseline.json` and fails if any question got worse. CI runs it on
  every pull request.

- `scripts/report_eval.py` summarises repeated eval runs with HyDE, and the
  manually started "Eval with HyDE" workflow runs three and reports them.

- OpenTelemetry tracing, off unless `OTEL_ENABLED=true`: a span for each query
  stage (HyDE, embedding, pre-filter, vector search, re-rank, synthesis), with
  the reason a search returned nothing and the token counts of Claude calls.
  `docker-compose.tracing.yml` adds Jaeger. See `docs/observability.md`.

- The API loads the embedding model and the re-ranker in the background at
  start-up, so the first query no longer waits for them (8.6 s before, 128 ms
  after, on an Apple M4).

- Log lines carry the trace ID next to the request ID, and each query log row
  stores its trace (migration `0004`). The admin page shows it in a query's
  details, as a link when `TRACE_URL` is set.

- `PUBLIC_DEMO=true` makes the API read-only for a public demo: it serves an
  allowlist of routes (reads, `/query`, `/feedback`) and answers 403 to the
  rest, including ingestion, deletes, `/gaps` (which calls Claude) and the
  query logs (which hold visitors' questions).
- In the public demo, `/query` is limited per visitor (10 an hour, 30 a day)
  and by a daily budget for Claude calls ($0.50), answering `429` with
  `Retry-After` when a limit is reached. Each question reserves its worst-case
  cost under a Postgres advisory lock and is settled with its real cost when
  the answer finishes (migration `0006`). `GET /demo/status` says how many
  questions a visitor has left.

- Each query log row stores the Claude tokens its query used and what they
  cost (migration `0005`), priced from `stepwise/pricing.py`.

### Removed

- The canned no-API-key demo (`DEMO_MODE`, `docker-compose.demo.yml` and the
  `demo/` fixtures). The live public demo, with its guardrails, replaces it.

### Changed

- The Anthropic SDK goes from 0.116 to 2.16, which sends API version 2026-10-21
  and the API key as `Authorization: Bearer`. Nothing in the code needed to change:
  no sampling parameters, documents in assistant turns, citations in user turns,
  Admin API reads, Text Completions, raw responses or custom HTTP clients. The SDK
  is now licensed under Apache 2.0 (earlier releases were MIT).

- The eval pages follow the redesign's rules: hairlines instead of boxed cards and
  tables, no coloured badges, and only failing verdicts marked. Both now show step
  retrieval, and a run's page lists the questions that got the right tutorial but
  no answering step.

- The chat page follows the redesign: one sidebar instead of the header and
  library panel, a question box with a tutorial menu, and answers with a video
  strip and step rows for each tutorial. The example questions are ones the
  library answers in full. Keyboard focus is clearly marked, and animations
  stop when the system asks for reduced motion.

- The web app has a light and a dark theme from the redesign, following the
  system setting (`next-themes`). The green-on-black palette, glow styles and
  colour-coded badges are gone, and no text is faded, monospace or under 13px.
  Fonts are Hanken Grotesk and Source Serif 4, replacing Space
  Grotesk and JetBrains Mono. axe finds no contrast violations in either theme.

- Relational data moves from SQLite to Postgres, with the schema managed by
  Alembic migrations instead of `create_all` plus hand-written `ALTER`s at
  startup. Set `DATABASE_URL` (`postgres://` and `postgresql://` URLs are
  accepted); `DB_PATH` is removed. The Docker image runs `alembic upgrade head`
  on start, `docker compose` adds a `db` service, and tests and CI run against
  real Postgres. Existing installs copy their data across with
  `scripts/sqlite_to_postgres.py` (see README, "Upgrading from SQLite").
  Postgres enforces foreign keys, so a `library_id` must name an existing
  library: the ingest, watcher, query and feedback endpoints now return 404 for
  an unknown one instead of creating orphaned rows.

- Vectors move from ChromaDB into Postgres with pgvector: step embeddings and
  tutorial centroids are `vector(896)` columns (migration `0002`, which needs a
  role allowed to `CREATE EXTENSION vector`). A tutorial's rows and vectors are
  now committed in one transaction, so a failed embed no longer leaves a
  tutorial that exists but can't be found. `chromadb` is no longer a dependency
  and `/ready` checks only the database. Existing installs copy their vectors
  across with `scripts/chroma_to_pgvector.py` (see README, "Upgrading from
  SQLite"); `stepwise check` and `GET /admin/consistency` report steps without
  vectors and drop the `vectors_missing_sqlite` bucket.

- Default Claude models updated to current releases. `CONSOLIDATION_MODEL` moves
  from `claude-sonnet-4-6` to `claude-sonnet-5`, which is both newer and cheaper
  ($2/$10 per MTok against $3/$15), and `STRUCTURING_MODEL` drops its date
  suffix to the current `claude-haiku-4-5`. `HYDE_MODEL` and `SYNTHESIS_MODEL`
  are unchanged. Set the environment variables to pin the previous IDs.
- `POST /ingest` returns 422 ("Not a YouTube video URL") for a URL it can't
  take a YouTube video ID from, instead of accepting it with a 202 and failing
  the job in the background.

### Fixed

- A follow-up question no longer sends itself twice. The chat page used to include
  the question being asked in its history, which took one of the 4 history messages
  the answer prompt keeps and pushed an older exchange out.

- In a container with a CPU limit, PyTorch now uses as many threads as the limit
  allows instead of one per core of the machine. In a 1-CPU container on a 6-core
  machine, re-ranking a search took 1,288 ms with 6 threads and 336 ms with 1.
  `OMP_NUM_THREADS`, if set, still wins.

- A question with no matching steps is saved to Recent: the page now saves when
  the answer stream ends rather than waiting for a `done` event, which the API
  doesn't send in that case.

- Datetimes in API responses end in `+00:00`. They were sent without an
  offset, so browsers outside UTC read them as local time: job, library and
  eval-run times were hours off, and so was a running job's elapsed time.
- Search compares a query with the text half of each step's vector. It compared
  whole vectors, and a query has no image, so steps with a screenshot looked
  further away than steps without one. `MAX_DISTANCE` (now 1.15) and
  `CENTROID_THRESHOLD` (0.5) are rescaled to match; stored vectors don't change.
- Step structuring no longer fails on every call. `structure_segment` passed
  `betas=` to the non-beta `messages.create`, which the SDK rejects with a
  `TypeError` before sending, so ingestion from every source (YouTube, Drive,
  Notion, screenshots) failed at the structuring stage. Prompt caching needs
  no beta flag; `cache_control` on the system prompt is unchanged.
- Submitting the same YouTube video in a different URL form (`youtu.be/ID` vs
  `youtube.com/watch?v=ID&t=...`) no longer creates a duplicate tutorial.
  `POST /ingest` checked for duplicates under the canonical URL but stored the
  tutorial under the URL as submitted; it now stores the canonical form.
  Tutorials ingested before this change keep the URL they were stored under.

## [0.1.0] - 2026-07-07

### Added

- Multimodal ingestion of YouTube videos, Google Drive recordings, Notion
  pages/databases, and screenshots.
- Claude-based step structuring (Haiku extraction, Sonnet consolidation) with
  trivial-step filtering and deduplication.
- Fused text + CLIP image embeddings indexed in ChromaDB, with SQLite/SQLAlchemy
  for relational data.
- HyDE retrieval with a cross-encoder re-ranking stage and streamed answer
  synthesis over SSE.
- Auto-ingestion watchers for YouTube channels, Drive folders, and Notion
  databases, plus a pollable endpoint.
- Query-log gap detection that clusters unanswered questions and suggests
  tutorials to record.
- FastAPI backend, Next.js dashboard, and a Zendesk sidebar prototype.
- Retrieval evaluation harness (`scripts/run_eval.py`).
- Libraries (workspaces) for corpus isolation: `GET`/`POST /libraries`, and a
  `library_id` accepted by every ingest/query/watcher/gaps/admin/tutorial
  endpoint (defaults to the built-in `local` library, so single-library setups
  are unchanged). Retrieval — both the tutorial pre-filter and the step search —
  is confined to the active library, and a **Workspace** selector in the web
  header switches it. Existing installs auto-migrate: the SQLite schema backfills
  rows into `local` and a one-time, metadata-only pass tags pre-existing Chroma
  vectors, with no re-embedding.
- Ingestion job observability: a job-detail view exposing source metadata,
  `started_at`, a `retryable` flag, and an `events` log of each pipeline stage;
  `POST /jobs/{id}/retry` (re-run a failed/cancelled YouTube job) and
  `POST /jobs/{id}/cancel` (pending jobs stop immediately, running jobs stop
  cooperatively at the next stage boundary); a web job-detail page; and
  friendlier, actionable ingestion error messages.
- Production operations polish: a `/ready` readiness probe that checks DB
  writability and Chroma reachability without loading ML models (`/health`
  stays a bare liveness check); `updated_at`/`completed_at` timestamps on
  ingestion jobs, surfaced via `/jobs` and `/jobs/{id}`; request IDs in API
  request logs and background job-failure logs; and a production checklist in
  the README (`API_KEY`, explicit `CORS_ORIGINS`, data-volume backups, model
  download/cache expectations).
- Open-source repository hygiene: `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`,
  `CODE_OF_CONDUCT.md`, `SUPPORT.md`, `CHANGELOG.md`, GitHub issue/PR templates,
  and Dependabot configuration.
- Stepwise-specific frontend README under `web/`.
- Complete packaging metadata in `pyproject.toml` (description, readme, license,
  authors, keywords, classifiers, and project URLs) and a "Releasing" checklist
  in `CONTRIBUTING.md` documenting the git-tag/GitHub-release flow. The project
  is intentionally not published to PyPI, enforced via the
  `Private :: Do Not Upload` classifier.
- Generated `constraints.txt` pinning the full runtime dependency tree for
  reproducible production Docker builds. The `Dockerfile` installs with
  `pip install -c constraints.txt .`; regenerate with `make lock` (resolves
  inside `python:3.11-slim`). `pyproject.toml` stays range-based for local dev
  and Dependabot. See "Dependency pinning" in `CONTRIBUTING.md`.

### Security

- Hardened public API input validation: bounds on query length, `top_k`,
  history size, list `limit`s, IDs, and uploads; watcher source types validated
  via an enum; watcher poll interval bounded.
- Mutable Pydantic/SQLAlchemy defaults replaced with `default_factory`/callables.
- Constant-time API key comparison (`hmac.compare_digest`); production CORS
  guidance plus a startup warning for wildcard-with-API-key.
- Image ingestion now rejects oversized files, verifies image content before
  writing, and guards against ZIP bombs (entry count, uncompressed size,
  compression ratio).
- Hardened the frame-serving route (`web/app/api/frame`) with `path.relative`
  containment (blocking sibling-prefix bypasses), NUL-byte rejection, an
  extension allow-list, and correct per-type content types — with real tests
  (`web/app/api/frame/route.test.ts`, run with `npm run test`).

### Changed

- Hardened the backend `Dockerfile`: copy source before installing so the build
  is reproducible, install runtime dependencies only (no dev extras), and run as
  a non-root user. The frontend production image now also runs as non-root.
- Expanded `.dockerignore` and `web/.dockerignore` to shrink the build context
  and keep secrets out of images.
- Centralized all Claude model IDs in `stepwise.config.Settings` with a
  per-stage setting each (`STRUCTURING_MODEL`, `HYDE_MODEL`, `SYNTHESIS_MODEL`,
  `CONSOLIDATION_MODEL`); removed the hard-coded `FAST_MODEL` from the retriever
  and renamed `CLAUDE_MODEL` → `CONSOLIDATION_MODEL`. Defaults are unchanged
  (behavior-equivalent). Documented how to choose/update models against
  Anthropic's model docs. **Migration:** if you set `CLAUDE_MODEL`, rename it to
  `CONSOLIDATION_MODEL`.

### Fixed

- Vector lifecycle consistency: deleting or reingesting a tutorial now removes
  both its step vectors and its `tutorial_centroids` entry from Chroma (previously
  the centroid was orphaned, leaving stale data in the retrieval pre-filter).
  Step vectors are deleted by `tutorial_id` so a reingest cannot leave stale
  vectors behind even when step IDs change. Added a `stepwise check` CLI command
  and `GET /admin/consistency` endpoint that report SQLite↔Chroma drift.
- Cleaned the lint/build verification baseline (ruff, ESLint, Next build) with
  no changes to application behavior.

[Unreleased]: https://github.com/Padraigobrien08/Stepwise/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Padraigobrien08/Stepwise/releases/tag/v0.1.0
