import difflib
import json
import logging
import time
import uuid
from collections.abc import Generator

import anthropic
from opentelemetry import trace
from pgvector.sqlalchemy import Vector
from sqlalchemy import func, select

from stepwise.config import settings
from stepwise.indexing.indexer import TEXT_EMB_DIM, _get_text_model, get_db_session
from stepwise.ml.registry import get_cross_encoder
from stepwise.models import QueryLogDB, StepDB, TutorialDB
from stepwise.pricing import cost_usd
from stepwise.tracing import current_trace_id, record_claude_call, tracer

log = logging.getLogger(__name__)

_client = None

TOP_K = 5
FETCH_K = 15        # candidates fetched before cross-encoder re-ranking

# Distances compare text with text (see _text_distance) and are squared L2 between
# unit vectors, so 2 - 2·cos, in [0, 4].
MAX_DISTANCE = 1.15

# Tutorial pre-filter: only restrict to top tutorials if the best centroid is
# within this distance. If all tutorials are far, search across all.
CENTROID_THRESHOLD = 0.5
TOP_TUTORIALS = 3

# Cross-encoder relevance gate (applied after re-ranking). The cross-encoder
# separates on-topic steps from cross-corpus bleed far better than L2 distance:
# strongly-covered queries score +1..+8, foreign-corpus steps (e.g. an unrelated
# Claude Code tutorial) score -9..-11. Two gates:
#   MIN_CE_SCORE   absolute floor — if even the best step is below it, treat the
#                  query as unanswerable and return no steps (no-answer behavior).
#   CE_DROP_GAP    relative floor — drop tail steps scoring far below the best
#                  kept step, so a strong top hit doesn't drag in weak bleed.
# The floor sits in a genuinely narrow band: the weakest legitimately-covered
# queries (e.g. "SEPA/BACS", a niche topic in a generic payment-methods video)
# bottom out around CE -6.3, while the strongest uncovered queries reach ~-7.0.
# -6.5 threads that gap on the eval, but the margin is thin — the unified
# no-answer synthesis prompt is the real backstop. See docs/evaluation.md.
MIN_CE_SCORE = -6.5
CE_DROP_GAP = 7.0


# ── Lazy-loaded models ────────────────────────────────────────────────────────

def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return _client


def _get_cross_encoder():
    return get_cross_encoder()


# ── HyDE ─────────────────────────────────────────────────────────────────────

def _hypothetical_step(query: str, history: list[dict]) -> tuple[str, object]:
    """Generate a fake step that would answer the query (HyDE); return it and the usage.

    Uses conversation history so follow-up queries like 'how do I undo that?'
    generate contextually correct hypotheticals.
    """
    messages = [
        {"role": m["role"], "content": m["text"]}
        for m in history[-3:]
        if m.get("text")
    ]
    messages.append({"role": "user", "content": query})

    response = _get_client().messages.create(
        model=settings.hyde_model,
        max_tokens=120,
        system=(
            "Write a single software tutorial step that directly answers the question. "
            "Format: 'Action title. Detailed description of the action.' "
            "Be specific and imperative. Output only the step text, nothing else."
        ),
        messages=messages,
    )
    record_claude_call(trace.get_current_span(), settings.hyde_model, response.usage)
    return response.content[0].text.strip(), response.usage


# ── Distance ─────────────────────────────────────────────────────────────────

def _text_distance(column, text_embedding: list[float]):
    """SQL for the distance between a query and the text half of a stored vector.

    Stored vectors are [text | image]. A query has no image, so comparing whole
    vectors would push away every step that has a screenshot.
    """
    text_half = func.subvector(column, 1, TEXT_EMB_DIM, type_=Vector(TEXT_EMB_DIM))
    return 2 * text_half.cosine_distance(text_embedding)


# ── Tutorial pre-filter ───────────────────────────────────────────────────────

def _relevant_tutorial_ids(
    text_embedding: list[float], library_id: str, exclude_id: str | None
) -> list[str] | None:
    """Return tutorial IDs to restrict search to, or None (search all in library).

    Ranks the library's tutorial centroids. If no centroid is close enough,
    returns None so the whole library is searched.
    """
    dist = _text_distance(TutorialDB.centroid, text_embedding)
    with get_db_session() as session:
        rows = session.execute(
            select(TutorialDB.id, dist)
            .where(TutorialDB.library_id == library_id, TutorialDB.centroid.isnot(None))
            .order_by(dist)
            .limit(TOP_TUTORIALS)
        ).all()
    if not rows:
        return None

    if rows[0][1] > CENTROID_THRESHOLD:
        return None  # nothing is close — don't restrict

    return [tid for tid, _ in rows]


# ── Core lookup ───────────────────────────────────────────────────────────────

def _search_steps(
    text_embedding: list[float], library_id: str, tutorial_ids: list[str] | None
) -> tuple[list[str], list[dict], list[float]]:
    """Nearest FETCH_K steps in the library, optionally limited to some tutorials.

    Returns (docs, metas, distances), nearest first.
    """
    dist = _text_distance(StepDB.embedding, text_embedding)
    query = select(StepDB, dist).where(
        StepDB.library_id == library_id, StepDB.embedding.isnot(None)
    )
    if tutorial_ids is not None:
        query = query.where(StepDB.tutorial_id.in_(tutorial_ids))

    docs, metas, distances = [], [], []
    with get_db_session() as session:
        for step, d in session.execute(query.order_by(dist).limit(FETCH_K)):
            docs.append(f"{step.title}. {step.description}")
            metas.append({
                "library_id": step.library_id,
                "tutorial_id": step.tutorial_id,
                "step_number": step.step_number,
                "step_id": step.id,
                "timestamp_start": step.timestamp_start or 0,
                "timestamp_end": step.timestamp_end,
                "visual_reference": step.visual_reference or "",
                "title": step.title,
                "description": step.description,
            })
            distances.append(d)
    return docs, metas, distances


@tracer.start_as_current_span("stepwise.retrieve")
def _lookup(
    query: str,
    library_id: str,
    tutorial_id: str | None,
    top_k: int,
    history: list[dict],
    allowed_tutorial_ids: list[str] | None = None,
    use_hyde: bool = True,
) -> tuple[list[str], list[dict], list[float], dict]:
    """Return (docs, metas, distances, timing_meta).

    Pipeline: HyDE → pre-filter → fetch → cross-encode → relevance gate → dedup.
    All retrieval is confined to ``library_id``.

    ``allowed_tutorial_ids`` restricts the search to a fixed set of tutorials
    (clean-corpus mode, used by the eval harness to avoid cross-corpus bleed).
    It bypasses the centroid pre-filter and cannot be combined with a pinned
    ``tutorial_id``.

    ``use_hyde=False`` embeds the query itself, so the lookup makes no Claude call
    and gives the same result every time (also for the eval harness).
    """
    span = trace.get_current_span()
    span.set_attribute("stepwise.hyde", use_hyde)
    t0 = time.monotonic()
    claude_calls: list[tuple[str, object]] = []  # (model, usage), for the query log

    if use_hyde:
        with tracer.start_as_current_span("stepwise.hyde"):
            hypo, usage = _hypothetical_step(query, history)
        claude_calls.append((settings.hyde_model, usage))
    else:
        hypo = query
    t_hyde = int((time.monotonic() - t0) * 1000)

    t1 = time.monotonic()
    with tracer.start_as_current_span("stepwise.embed"):
        text_embedding = _get_text_model().encode(hypo, convert_to_numpy=True).tolist()

    # Which tutorials to search — every branch is scoped to the library.
    tutorial_ids_searched = None
    if tutorial_id:
        search_ids = [tutorial_id]
    elif allowed_tutorial_ids is not None:
        # Clean-corpus mode: search only the intended corpus, skip the pre-filter.
        tutorial_ids_searched = list(allowed_tutorial_ids)
        search_ids = tutorial_ids_searched
    else:
        with tracer.start_as_current_span("stepwise.prefilter") as prefilter_span:
            tutorial_ids_searched = _relevant_tutorial_ids(
                text_embedding, library_id, exclude_id=tutorial_id
            )
            prefilter_span.set_attribute(
                "stepwise.prefilter.tutorials", len(tutorial_ids_searched or [])
            )
        search_ids = tutorial_ids_searched or None

    with tracer.start_as_current_span("stepwise.vector_search") as search_span:
        docs, metas, distances = _search_steps(text_embedding, library_id, search_ids)
        search_span.set_attribute("stepwise.candidates", len(docs))
    t_retrieval = int((time.monotonic() - t1) * 1000)

    timing = {
        "hypothetical_text": hypo,
        "tutorial_ids_searched": tutorial_ids_searched,
        "latency_hyde_ms": t_hyde,
        "latency_retrieval_ms": t_retrieval,
        "ce_scores": {},  # filled below
        "claude_calls": claude_calls,
    }

    if not docs:
        span.set_attribute("stepwise.outcome", "no_candidates")
        return [], [], [], timing

    triples = [
        (d, m, dist)
        for d, m, dist in zip(docs, metas, distances)
        if dist <= MAX_DISTANCE
    ]
    span.set_attribute("stepwise.within_cutoff", len(triples))
    if not triples:
        span.set_attribute("stepwise.outcome", "past_cutoff")
        return [], [], [], timing

    # Cross-encoder re-rank + relevance gate — capture scores for logging.
    # Runs for a single candidate too, so the no-answer floor can reject a lone
    # weak match instead of always surfacing it.
    try:
        # The span records the exception, if any, before the except below catches it.
        with tracer.start_as_current_span("stepwise.rerank") as rerank_span:
            ce = _get_cross_encoder()
            pairs = [(query, doc) for doc, _, _ in triples]
            scores = ce.predict(pairs).tolist()
            timing["ce_scores"] = {
                m["step_id"]: round(float(s), 4)
                for (_, m, _), s in zip(triples, scores)
            }
            ranked = sorted(zip(triples, scores), key=lambda x: x[1], reverse=True)

            top_ce = ranked[0][1]
            rerank_span.set_attribute("stepwise.rerank.top_score", float(top_ce))
            if top_ce < MIN_CE_SCORE:
                # Best candidate is below the absolute floor — nothing here answers
                # the query. Return no steps so the caller can say so.
                span.set_attribute("stepwise.outcome", "below_floor")
                return [], [], [], timing
            keep_floor = max(MIN_CE_SCORE, top_ce - CE_DROP_GAP)
            triples = [t for t, s in ranked if s >= keep_floor]
            rerank_span.set_attribute("stepwise.rerank.kept", len(triples))
    except Exception:
        span.set_attribute("stepwise.rerank.failed", True)
        log.warning("Cross-encoder re-ranking failed, falling back to distance order")

    if tutorial_id:
        triples.sort(key=lambda t: t[1].get("step_number", 0))

    triples = _dedup_results(triples)
    triples = triples[:top_k]
    span.set_attribute("stepwise.outcome", "answered")
    span.set_attribute("stepwise.steps_returned", len(triples))

    docs_f, metas_f, dists_f = zip(*triples)
    return list(docs_f), list(metas_f), list(dists_f), timing


def _dedup_results(triples: list[tuple]) -> list[tuple]:
    """Drop steps ≥85% similar to an already-kept step (best-ranked copy wins)."""
    kept: list[tuple] = []
    kept_texts: list[str] = []
    for doc, meta, dist in triples:
        low = doc.lower()
        if any(difflib.SequenceMatcher(None, low, t).ratio() >= 0.85 for t in kept_texts):
            continue
        kept.append((doc, meta, dist))
        kept_texts.append(low)
    return kept


# ── Tutorial info helpers ─────────────────────────────────────────────────────

def _fetch_tutorial_info(metas: list[dict]) -> dict[str, dict]:
    unique_ids = list({m["tutorial_id"] for m in metas})
    info: dict[str, dict] = {}
    with get_db_session() as session:
        # Every step of each tutorial, not just the retrieved ones. No video length
        # is stored, so the last step's end time stands in for it: a lower bound,
        # and None when the tutorial has no times (screenshots, Notion).
        stats = {
            tid: (count, last_end)
            for tid, count, last_end in session.execute(
                select(StepDB.tutorial_id, func.count(), func.max(StepDB.timestamp_end))
                .where(StepDB.tutorial_id.in_(unique_ids))
                .group_by(StepDB.tutorial_id)
            )
        }
        for tid in unique_ids:
            t = session.get(TutorialDB, tid)
            if t:
                video_id = (t.meta or {}).get("video_id") if t.meta else None
                info[tid] = {
                    "tutorial_title": t.title,
                    "source_url": t.source_url,
                    "source_type": t.source_type,
                    "video_id": video_id,
                    "tutorial_step_count": stats.get(tid, (0, None))[0],
                    "tutorial_length_s": stats.get(tid, (0, None))[1],
                }
    return info


def _build_steps_out(
    docs: list[str],
    metas: list[dict],
    tutorial_info: dict[str, dict],
    distances: list[float],
    ce_scores: dict[str, float],
) -> list[dict]:
    return [
        {
            "step_number": m["step_number"],
            "step_id": m["step_id"],
            "tutorial_id": m["tutorial_id"],
            "timestamp_start": m.get("timestamp_start"),
            "timestamp_end": m.get("timestamp_end"),
            "visual_reference": m.get("visual_reference") or None,
            "text": doc,
            "title": m.get("title"),
            "description": m.get("description"),
            "distance": round(float(dist), 4),
            "ce_score": ce_scores.get(m["step_id"]),
            **tutorial_info.get(m["tutorial_id"], {}),
        }
        for doc, m, dist in zip(docs, metas, distances)
    ]


def _write_query_log(
    query: str,
    library_id: str,
    tutorial_id: str | None,
    history: list[dict],
    metas: list[dict],
    distances: list[float],
    timing: dict,
    answer_text: str,
    latency_synthesis_ms: int,
    total_latency_ms: int,
) -> None:
    """Fire-and-forget write to query_logs table. Returns what the Claude calls cost."""
    calls = [(model, u) for model, u in timing.get("claude_calls", []) if u is not None]
    cost = sum(cost_usd(model, u.input_tokens, u.output_tokens) for model, u in calls)
    try:
        ce_scores = timing.get("ce_scores", {})
        steps_returned = [
            {
                "step_id": m["step_id"],
                "distance": round(float(d), 4),
                "ce_score": ce_scores.get(m["step_id"]),
            }
            for m, d in zip(metas, distances)
        ]
        with get_db_session() as session:
            session.add(QueryLogDB(
                id=str(uuid.uuid4()),
                library_id=library_id,
                query_text=query,
                hypothetical_text=timing.get("hypothetical_text"),
                tutorial_scoped=tutorial_id,
                tutorial_ids_searched=timing.get("tutorial_ids_searched"),
                steps_returned=steps_returned,
                answer_text=answer_text,
                history_length=len(history),
                latency_hyde_ms=timing.get("latency_hyde_ms"),
                latency_retrieval_ms=timing.get("latency_retrieval_ms"),
                latency_synthesis_ms=latency_synthesis_ms,
                total_latency_ms=total_latency_ms,
                trace_id=current_trace_id(),
                input_tokens=sum(u.input_tokens for _, u in calls) if calls else None,
                output_tokens=sum(u.output_tokens for _, u in calls) if calls else None,
                cost_usd=cost if calls else None,
            ))
            session.commit()
    except Exception:
        log.exception("Failed to write query log")
    return cost


def _build_synthesis_messages(context: str, query: str, history: list[dict]) -> list[dict]:
    """Build Claude messages with conversation history for multi-turn context."""
    messages = []
    for msg in history[-4:]:
        role = msg.get("role")
        text = msg.get("text") or msg.get("answer") or ""
        if role in ("user", "assistant") and text:
            messages.append({"role": role, "content": text})
    messages.append({"role": "user", "content": f"Context steps:\n{context}\n\nQuestion: {query}"})
    return messages


# The chat page shows these markers as source numbers. Only the streaming path
# uses them: query_steps feeds the Zendesk app, which would show raw "[1]"s.
CITED_SYSTEM_PROMPT = (
    "You are a tutorial assistant. Answer the user's question in 1-3 sentences "
    "using ONLY the numbered context steps. Be direct. After each claim, add the "
    "number of the step that supports it in square brackets, like [2]; use only "
    "numbers from the context. Put code, keys, file names, environment variables "
    "and HTTP headers in backticks. The reader can't see these steps, so refer to "
    "them as the tutorials, never as context or steps provided. If the tutorials "
    "don't fully answer the question, say plainly what they don't cover, and cite "
    "only what they do."
)


def _cited_context(docs: list[str]) -> str:
    """Context steps numbered 1..n in the order returned, the numbers the page shows."""
    return "\n".join(f"[{i}] {doc}" for i, doc in enumerate(docs, 1))


# ── Public API ────────────────────────────────────────────────────────────────

def query_steps_stream(
    query: str,
    library_id: str = settings.default_library_id,
    tutorial_id: str | None = None,
    top_k: int = TOP_K,
    history: list[dict] | None = None,
) -> Generator[str, None, float]:
    """SSE generator: yields steps immediately, then streams the Claude answer.

    Returns what the Claude calls cost, which
    `yield from` hands to the caller; the public demo settles its budget with it.
    """
    history = history or []
    t_start = time.monotonic()

    docs, metas, distances, timing = _lookup(
        query, library_id, tutorial_id, top_k, history
    )

    if not docs:
        yield f"data: {json.dumps({'type': 'steps', 'steps': []})}\n\n"
        return _write_query_log(query, library_id, tutorial_id, history, [], [], timing, "", 0,
                                int((time.monotonic() - t_start) * 1000))

    tutorial_info = _fetch_tutorial_info(metas)
    steps_out = _build_steps_out(docs, metas, tutorial_info, distances, timing.get("ce_scores", {}))
    yield f"data: {json.dumps({'type': 'steps', 'steps': steps_out})}\n\n"

    messages = _build_synthesis_messages(_cited_context(docs), query, history)

    t_synth = time.monotonic()
    answer_parts: list[str] = []
    # Not start_as_current_span: the server resumes this generator in a new context
    # for each chunk, and a span made current in one can't be detached in another.
    synth_span = tracer.start_span("stepwise.synthesis")
    try:
        with _get_client().messages.stream(
            model=settings.synthesis_model,
            max_tokens=300,
            system=CITED_SYSTEM_PROMPT,
            messages=messages,
        ) as stream:
            for text in stream.text_stream:
                answer_parts.append(text)
                yield f"data: {json.dumps({'type': 'token', 'text': text})}\n\n"
            usage = stream.get_final_message().usage
            record_claude_call(synth_span, settings.synthesis_model, usage)
            timing["claude_calls"].append((settings.synthesis_model, usage))
    except Exception as exc:
        synth_span.record_exception(exc)
        synth_span.set_status(trace.Status(trace.StatusCode.ERROR))
        raise
    finally:
        # Also runs if the client disconnects mid-answer (GeneratorExit at a yield).
        synth_span.end()

    latency_synthesis = int((time.monotonic() - t_synth) * 1000)
    total_latency = int((time.monotonic() - t_start) * 1000)
    cost = _write_query_log(query, library_id, tutorial_id, history, metas, distances, timing,
                            "".join(answer_parts), latency_synthesis, total_latency)

    yield f"data: {json.dumps({'type': 'done'})}\n\n"
    return cost


def query_steps(
    query: str,
    library_id: str = settings.default_library_id,
    tutorial_id: str | None = None,
    top_k: int = TOP_K,
    history: list[dict] | None = None,
) -> dict:
    """Synchronous version (used by Zendesk sidebar and tests)."""
    history = history or []
    t_start = time.monotonic()
    docs, metas, distances, timing = _lookup(
        query, library_id, tutorial_id, top_k, history
    )

    if not docs:
        _write_query_log(query, library_id, tutorial_id, history, [], [], timing, "", 0,
                         int((time.monotonic() - t_start) * 1000))
        return {"answer": "No relevant steps found.", "steps": []}

    tutorial_info = _fetch_tutorial_info(metas)
    steps_out = _build_steps_out(docs, metas, tutorial_info, distances, timing.get("ce_scores", {}))
    context = "\n".join(
        f"Step {m['step_number']} [{m.get('timestamp_start', 0):.0f}s]: {doc}"
        for doc, m in zip(docs, metas)
    )
    messages = _build_synthesis_messages(context, query, history)
    t_synth = time.monotonic()
    with tracer.start_as_current_span("stepwise.synthesis") as synth_span:
        response = _get_client().messages.create(
            model=settings.synthesis_model,
            max_tokens=300,
            system=(
                "You are a tutorial assistant. Answer the user's question in 1-3 sentences "
                "using ONLY the provided context steps. Be direct. "
                "If the steps don't answer the question, say so clearly."
            ),
            messages=messages,
        )
        record_claude_call(synth_span, settings.synthesis_model, response.usage)
    timing["claude_calls"].append((settings.synthesis_model, response.usage))
    answer = response.content[0].text.strip()
    latency_synthesis = int((time.monotonic() - t_synth) * 1000)
    _write_query_log(query, library_id, tutorial_id, history, metas, distances, timing,
                     answer, latency_synthesis, int((time.monotonic() - t_start) * 1000))
    return {"answer": answer, "steps": steps_out}
