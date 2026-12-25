# Stepwise

Ask a question about a library of tutorial videos and get the steps that answer it, each with its time in the video and a screenshot.

[![CI](https://github.com/Padraigobrien08/Stepwise/actions/workflows/ci.yml/badge.svg)](https://github.com/Padraigobrien08/Stepwise/actions/workflows/ci.yml)

![An answer citing three steps from two tutorial videos, each placed on a strip of its video](docs/assets/answer-with-sources.png)

Support and onboarding teams record a lot of screen-share tutorials. The answer someone needs is usually thirty seconds somewhere in a twenty-minute video, and half of it is on screen rather than in what's said. Stepwise turns each video, Notion page or folder of screenshots into timestamped steps, reading the frames as well as the transcript. Ask it a question and it finds the steps that answer it, writes a short answer that cites them by number, and links each one to its moment in the video.

## How it works

**Ingestion.** Captions, or Whisper when there are none, give the transcript, and ffmpeg takes a frame every 5 seconds. Near-identical frames are dropped before anything reaches Claude. The transcript is split into segments sized to the video's length, and Claude Haiku turns each segment and its frames into steps with tool use: a title, a description, an action type and a confidence. Claude Sonnet then merges fragments into fuller steps, and filler such as intros and outros is filtered out. Each step is stored in Postgres with an 896-dimension vector: 384 for its text (all-MiniLM-L6-v2) and 512 for its screenshot (CLIP).

**Answering a question.**

1. Claude Haiku writes a hypothetical step that would answer it ([HyDE](docs/hyde.md)), and that is embedded instead of the question.
2. pgvector returns the 15 nearest steps by their text vectors, and steps beyond a distance cutoff are dropped.
3. A cross-encoder (ms-marco-MiniLM-L-6-v2) re-scores the rest. If even the best step scores too low, Stepwise answers that the tutorials don't cover the question.
4. Near-duplicates are removed and the top 5 steps are kept.
5. Claude Haiku streams a short answer that cites the steps as [1], [2]. The page shows each tutorial's steps on a strip of its video, so a citation is one click from the moment it refers to.

## How I know it works

The eval is 56 Stripe support questions against 8 tutorials (299 steps). 36 of the questions have an answer in the tutorials and 20 don't; for those, the right result is to return nothing. Each answerable question is labelled with the steps that answer it, not just the right tutorial, because getting the right video with the wrong steps is still a wrong answer. Questions q01 to q25 were used to tune the thresholds; q26 to q56 never were.

| Without HyDE, 23 Dec 2026 | Result |
| --- | --- |
| A step that answers it in the top 5 | 25 of 36 |
| The right tutorial ranked first | 25 of 36 |
| Nothing returned when nothing answers it | 14 of 20 |

With HyDE, four runs ranked the right tutorial first for 27, 28, 28 and 28 of the 36, but found an answering step for 22, 25, 25 and 25, so HyDE helps find the video more than the step. CI runs the eval without Claude on every pull request and fails if any question does worse than the committed baseline.

Answers were checked separately with real Claude calls (36 questions, two prompts, $0.09). Every source number pointed at a step that had been sent. With the first prompt, 10 of 32 answers called the steps "context" ("the context steps don't cover this"), a word users never see; with the revised one, 0 of 31. Details are in [docs/evaluation.md](docs/evaluation.md).

## What didn't work

Each experiment had its rule written down before it ran, and is kept whether it passed or not.

- **A looser distance cutoff.** Better on the tuned questions, worse on the held-out ones (20 to 18 of 31). Rejected.
- **Fetching 30 candidates instead of 15.** Changed nothing. Tracing each step through the pipeline showed the answering step was fetched and then ranked low by the re-ranker, so the fetch wasn't the bottleneck.
- **A stronger re-ranker** (bge-reranker-v2-m3). Found answering steps for 30 of 36 questions instead of 28, but took 11.6 s per search and 2.3 GB of memory in a 1-CPU, 2 GB container. Too slow for the host.
- **Keyword search beside vector search.** Three more answering steps, but three questions with no answer were now given steps, and every gain was on a tuned question. Not shipped.

One side finding did ship. PyTorch sizes its thread pool from the machine's cores, not a container's CPU limit, so in a 1-CPU container it ran 6 threads that fought over one CPU. Sizing threads to the limit cut re-ranking from 1,288 ms to 336 ms.

## Engineering

- **Tests:** 262 Python cases and 41 web tests. CI also lints, type-checks, builds the Docker image, runs CodeQL and Trivy scans, and runs the retrieval eval.
- **Observability:** OpenTelemetry spans for every stage of a query, trace IDs in the logs, and the token cost of each query recorded ([docs/observability.md](docs/observability.md)). The first trace showed an 8.6 s first query, mostly model loading, which the API now does at start-up.
- **Cost:** about $0.0015 per answered question on Claude Haiku 4.5, including the HyDE call.
- **Public demo mode:** read-only, 10 questions an hour and 30 a day per visitor, and a $0.50 daily budget across all visitors, checked before each Claude call.
- **Accessibility:** no axe violations on the chat or eval pages, in light and dark, on desktop and phone.

Also built: watching YouTube channels, Drive folders and Notion databases for new content; grouping the questions the library couldn't answer into named gaps; a Zendesk sidebar prototype; and separate libraries per team. See [docs/reference.md](docs/reference.md).

## Limitations

- The eval is small: 56 simulated support questions about one product. A few questions moving changes the results noticeably.
- The re-ranker is sized for a cheap host. A stronger one ranks better but needs far more CPU than the demo has.
- 6 of the 20 questions with no answer still get steps returned. The threshold that stops that sits in a narrow band, so the answer prompt is the second line of defence.
- Not deployed yet.

## Quickstart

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

## More

- [docs/reference.md](docs/reference.md): API, configuration, libraries, watchers and gap detection, production checklist
- [docs/evaluation.md](docs/evaluation.md): the eval, its results and every experiment
- [docs/architecture.md](docs/architecture.md), [docs/hyde.md](docs/hyde.md), [docs/observability.md](docs/observability.md), [docs/integrations.md](docs/integrations.md)

## Repository layout

```
stepwise/
├── api/            FastAPI app: ingestion, questions, watchers, gaps, admin, public demo limits
├── ingestion/      YouTube, Drive, Notion and screenshots; watchers; frame dedup
├── alignment/      transcript segmentation sized to video length
├── structuring/    Claude step extraction, consolidation, filtering
├── indexing/       text and CLIP embeddings, pgvector
├── retrieval/      HyDE, vector search, re-ranking, streamed answers
└── analysis/       gap detection from query logs

web/                Next.js app: chat, library, evals, watchers, gaps, admin
zendesk-app/        Zendesk sidebar prototype
scripts/            eval harness, corpus tools, experiment scripts
docs/               reference, evaluation, architecture, observability
```
