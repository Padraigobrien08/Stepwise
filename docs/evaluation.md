# Retrieval evaluation

How we measure Stepwise retrieval quality, and the results of the retrieval
tuning pass.

## What we measure

`scripts/eval_queries.json` holds 56 simulated Stripe support tickets. Each
query carries ground-truth targets so the eval can score itself:

| field | meaning |
| --- | --- |
| `expected_video_ids` | ingested tutorial(s) whose steps actually answer the query, by YouTube `video_id` (stable across re-ingests, unlike UUID tutorial IDs) |
| `coverage` | `full` — a tutorial directly covers it · `partial` — a tutorial touches it · `none` — **no** ingested tutorial covers it, so the correct behavior is to return no steps |
| `expected_topics` | legacy topic hints (q01–q25 only, kept for reference) |

`intended_corpus_video_ids` lists the 6 Stripe tutorials the eval is designed
around. Ground truth was assigned by reading the actual extracted step titles of
each ingested tutorial, not by inspecting retrieval output.

q26–q56 were added on 2026-12-21 and are synthetic. Claude wrote 64 questions from
topic names alone, without seeing the tutorials. A separate Claude instance
labelled them by reading every Stripe step, without seeing search results, and
quoted the step behind each answer. Repeats and doubtful labels were dropped, 35
were picked by a rule fixed in advance, and a person reviewed those and dropped 4
more. The questions were committed before retrieval was run on them, so their
first score is a held-out one: the thresholds were tuned on q01–q25 only.

## Three metrics — do not conflate them

A no-answer win on an uncovered query is **not** the same as retrieving the
right step. Reporting only the combined number inflates the picture, so the
harness (`scripts/run_eval.py`) reports three separate metrics:

1. **Answerable retrieval pass rate** *(the headline / conservative metric)* —
   over queries whose corpus has coverage (`full`/`partial`): PASS if the top
   step is in an expected tutorial, PARTIAL if any top-k step is, MISS otherwise.
2. **No-answer calibration** — over uncovered (`coverage: none`) queries: the
   fraction that correctly return no steps instead of surfacing something
   irrelevant.
3. **Overall support success** — strict PASS across all queries (answerable-PASS +
   no-answer-correct). Reported for completeness, but never quoted alone: it
   climbs whenever *either* sub-metric does, so it hides regressions.

A fourth number, **step retrieval**, is reported but gates nothing yet. The three
above count a hit when a step comes from the right *tutorial*, even if it isn't the
step that answers the question. Each answerable question therefore also lists
`expected_steps`: the steps that answer it on their own, as `<video_id>#<step_number>`.
A question scores a step hit when any of them is in the top k. The runner lists the
questions that got the right tutorial but none of these steps. The labels were
drafted from the step text alone, with no retrieval scores, and reviewed by hand.
`scripts/label_steps.py` lists each question with every step of its tutorials, for
writing or checking them. `--self-check` fails on a label that isn't a step of an
expected tutorial.

Per query the runner also reports retrieved tutorial/step IDs, L2 distance,
cross-encoder score, `expected_in_top_k`, and any **cross-corpus bleed** (steps
from tutorials outside the intended corpus).

## Clean-corpus vs full-index mode, and why bleed matters

The index holds 11 tutorials but only 6 are the intended Stripe corpus. The rest
— a 182-step and a 24-step *Claude Code* tutorial, a test-image tutorial, an
empty "test" drive tutorial, and the excluded `ArD4oZDtL_0` (see
[failure modes](#remaining-failure-modes)) — are **cross-corpus bleed**: unrelated content that
can surface in Stripe answers.

- **Full-index mode** (default) searches everything, so bleed is possible and is
  reported as a first-class metric. This is the realistic production condition
  today, where multiple corpora share one index.
- **Clean-corpus mode** (`--clean-corpus`) restricts the search to
  `intended_corpus_video_ids`, bypassing the centroid pre-filter. Bleed is 0 by
  construction — it isolates *ranking* quality from *scoping* failures.

The gap between the two modes is the cost of not scoping the index. The eval can
enforce that boundary, but users need it in the product itself — that is what the
workspace/library scoping work is for.

## Running it

```bash
# Offline smoke path — validates the queries file + scoring logic, no network/models
python scripts/run_eval.py --self-check

# In-process (no server; loads models, needs ANTHROPIC_API_KEY)
python scripts/run_eval.py --in-process

# Clean-corpus mode — restrict retrieval to the 6 intended tutorials only
python scripts/run_eval.py --in-process --clean-corpus

# Against a running API
python scripts/run_eval.py --api http://localhost:8000

# Legacy manual 1/2/3 scoring
python scripts/run_eval.py --in-process --interactive
```

### Without Claude, on the committed corpus

`scripts/eval_corpus/` holds the step text and screenshot vectors of the 6 Stripe
tutorials plus the 2 Claude Code ones that act as distractors, so the eval runs
without ingesting anything. Load it into an empty, migrated database:

```bash
python scripts/eval_corpus.py load
python scripts/run_eval.py --in-process --no-hyde
```

`--no-hyde` embeds the query itself instead of a Claude-written answer. That makes
runs free and repeatable, but it isn't the pipeline users get, so don't compare its
numbers with runs that use HyDE. The saved config has `hyde_model: null` for these.

After adding questions to `scripts/eval_queries.json`, label them by reading the
corpus, then run `python scripts/check_eval_labels.py`. It scores each question
against every Stripe step and lists the labels worth re-reading. A warning is not
proof: the scorer is the retriever's own re-ranker, and it can be wrong.

Timestamped runs are written to `scripts/eval_results_*.json` (git-ignored
scratch). The curated, committed benchmarks live in `docs/eval/`.

Auto-scored runs are also saved to Postgres (`DATABASE_URL`): one `eval_runs`
row with the metrics, the config, the git sha and the queries file's sha256, and
one `eval_case_results` row per query, keyed by its `id`. Pass `--no-save` to
skip this. Interactive runs are not saved.

### Checking for regressions

```bash
python scripts/compare_eval.py                    # latest saved run against the baseline
python scripts/compare_eval.py --write-baseline   # accept the latest run
```

`scripts/eval_baseline.json` holds the expected verdict of every question for the
run above. The comparison fails if any question gets worse, even if others improve,
because a total can stay level while different questions break. It refuses to compare
runs that used different questions, labels, `top_k`, corpus mode or HyDE setting, or
where the re-ranker didn't run. Changed thresholds and models are compared, since
judging those is the point.

CI runs this on every pull request (the "Retrieval eval" job). To accept a loss,
commit a new baseline with the change that caused it.

### With HyDE, as users get it

The check above skips HyDE. To measure the real pipeline, start the "Eval with HyDE"
workflow by hand from the Actions tab. It needs an `EVAL_ANTHROPIC_API_KEY` secret,
runs the eval three times (168 short Claude calls) and gates nothing, because Claude's
wording, and so the verdicts, vary between runs. Locally:

```bash
for i in 1 2 3; do python scripts/run_eval.py --in-process; done
python scripts/report_eval.py --last 3
```

First result (2026-12-21, `claude-haiku-4-5`, committed corpus, strict pass):

| | No HyDE | HyDE, three runs |
| --- | --- | --- |
| Answerable | 25/36 | 29, 28, 26 |
| No-answer | 14/20 | 14, 13, 11 |

HyDE found more answers but was worse at staying quiet when there wasn't one. The
runs differ by up to three questions, so don't read much into a smaller change.

### Source numbers in answers

The retrieval eval never reads the answer, so `scripts/eval_citations.py` checks the
`[1]` markers the chat page shows. It runs the 36 answerable questions through
`query_steps_stream` and checks that each answer cites a step (or says the tutorials
don't cover the question), cites only steps that were sent, and never calls them
"context". Each run saves every answer with its steps in
`scripts/citation_results_*.json`, to be read as well as counted: the checks can't
tell whether a number supports its claim. About $0.05 a run with `claude-haiku-4-5`.

```bash
python scripts/eval_citations.py --budget 0.50
```

First results (2026-12-23, committed corpus, with HyDE):

| | First prompt | Revised prompt |
| --- | --- | --- |
| Answers (others found no steps) | 32 | 31 |
| Cite a step, or say they can't | 31 | 31 |
| Only numbers that were sent | 32 | 31 |
| No "context" in the text | 22 | 31 |

The first prompt's answers told users "the context steps don't cover…". The revised one
says the reader can't see the steps, so they are "the tutorials". Reading the answers,
every number in both runs pointed at a step that supports its claim. Answers that say
what the tutorials don't cover now also cite what they do, which sometimes lists
unrelated steps that were found (q19, q25).

## Before / after (full index)

Committed artifacts:
[`docs/eval/baseline_full_index.json`](eval/baseline_full_index.json) (pre-tuning)
and
[`docs/eval/retrieval_quality_pass_full_index.json`](eval/retrieval_quality_pass_full_index.json)
(after). Both were produced by one A/B run that **pins the HyDE hypothetical and
candidate fetch per query**, then applies the old vs new post-processing to the
*same* candidates — so the delta reflects the tuning, not HyDE's run-to-run
variance.

| metric | before | after |
| --- | --- | --- |
| **Answerable retrieval pass rate** *(headline)* | 82% (14/17) | **82% (14/17)** |
| No-answer calibration | 12% (1/8) | **75% (6/8)** |
| Overall support success | 60% (15/25) | 80% (20/25) |
| Queries with cross-corpus bleed | 3 | 1 |

The tuning's value is concentrated where it should be: **answerable retrieval is
unchanged** (the relevance gate does not clip real answers), while no-answer
calibration and bleed improve sharply. The headline metric is deliberately the
one that did *not* move, so we are not claiming credit for no-answer wins.

> HyDE is generative, so absolute numbers drift by ~±1–2 queries between draws;
> the committed artifacts are a single self-consistent snapshot. The *shape*
> (answerable flat, no-answer up, bleed down) is stable across draws.

These numbers use the labels from before 2026-12-21, when q07, q08 and q12 moved
from uncovered to covered and q24 gained a second tutorial, and they cover q01–q25
only. Newer runs can't be compared with this table.

### What changed

1. **Cross-encoder relevance gate** (`stepwise/retrieval/retriever.py`). After
   re-ranking, two floors:
   - `MIN_CE_SCORE = -6.5` — if even the best step is below it, return no steps
     (no-answer). This threads a genuinely narrow band: the weakest
     legitimately-covered query ("SEPA/BACS", CE ≈ −6.3) sits just above the
     strongest uncovered query (CE ≈ −7.0). −6.5 protects the former while
     rejecting the latter, but the margin is thin.
   - `CE_DROP_GAP = 7.0` — drop tail steps scoring far below the best kept step.
2. **Cross-encoder now runs for a single candidate too** (previously skipped when
   only one survived the distance filter), so a lone weak match can be rejected.
3. **Clean-corpus mode** (`allowed_tutorial_ids` on `_lookup`, exposed
   via `run_eval.py --clean-corpus`).
4. **`distance` and `ce_score` are now returned per step** by `/query` and
   `/query/sync`.
5. **Unified grounded-answer instruction.** `/query/sync` previously omitted the
   "if the steps don't answer the question, say so clearly" line that `/query`
   had; both now use the identical synthesis prompt. This is the real backstop
   for the no-answer cases the CE floor can't catch (below).

## Experiments

Each one is written down before it runs, with what it should change, and kept
whatever the result.

### Fetch 30 candidates instead of 15 (2026-12-23)

`scripts/trace_steps.py` follows each labelled step through the retriever. Without
HyDE, the answering steps of q21, q22 and q25 are not among the 15 nearest steps
fetched for re-ranking: they rank 29 to 69 by distance. The slots go to other Stripe
steps and to the right tutorial's other steps, not to the Claude Code tutorials.

**Prediction**, from the cross-encoder scores the trace gives, before the run:

- Step retrieval: 25 → 26 of 36. Only q22 gains, through step 7 (distance rank 29,
  CE −0.73, over its keep floor of −1.08). q21's and q25's steps get fetched but
  fall under the keep floor (CE −3.43 and −7.77 against −2.29; −6.19 against
  −3.34), so they stay out.
- Verdicts: no answerable question gets worse. The risk is the 20 no-answer
  questions: more candidates give an uncovered question more chances to clear
  the −6.5 floor, so one or two might now return steps.
- Kept if step retrieval rises and no verdict gets worse; otherwise rejected.

**Result: rejected.** The prediction was wrong about q22. Step retrieval stayed at 25
of 36 and every verdict matched the baseline (`compare_eval.py`: 0 worse, 0 better).
Six questions' returned steps changed, all below the top hit.

q22's pricing step was fetched (rank 29 of 30) and cleared the keep floor, as
predicted, but then ranked 16th of 16 kept steps by the cross-encoder, below the
top 5. The prediction checked the keep floor and forgot the top-5 cut. Steps such as
"Sign In or Create a Stripe Account" (+3.35) score well above "Configure Product
Pricing" (−0.73) for "How do I create a product and price in Stripe?".

So the fetch is not what holds q22 back: the cross-encoder's ranking is. Fetching
more only gives it more candidates to rank above the answer, for twice the
re-ranking work. FETCH_K stays at 15. The next experiment is the re-ranker itself.

### Re-rank by step: four cross-encoders (2026-12-23)

A comparison on 2026-12-21 (`scripts/compare_rerankers.py`) kept the current
re-ranker, `ms-marco-MiniLM-L6-v2`. It measured tutorials only, because there were
no step labels yet. The fetch experiment above showed the failure now is the
ordering of the 15 fetched steps: q22's answer was fetched and ranked last.

**Measure.** For each model and each labelled question, the 15 nearest steps are
ordered by the model's score. A step hit is a labelled answering step in the top 5.
No score gates, since each model has its own scale, so the current model's count
here can differ from the eval's 25. It is measured the same way as the others,
which is what the comparison needs. Also kept: held-out AUC (answerable vs
uncovered, q26–q56) and median CPU time per search, on this laptop with 4 threads.

**Rule**, set before the run. It trades accuracy against speed, as asked:

1. A model can replace the current one only if it gets at least 2 more step hits,
   its held-out AUC is no lower, and it takes at most 1.5 s per search.
2. Of the models that qualify, pick the fastest whose step hits are within 1 of
   the best.
3. If none qualifies, keep the current model.

The earlier comparison's limit was 0.5 s. It is raised to 1.5 s here on purpose,
because accuracy is now measured by step. That decision was made knowing
`bge-reranker-v2-m3` took about 1 s before, so it is not blind.

**Prediction:** `bge-reranker-v2-m3` gets the most step hits, at least 2 more than
the current model, and qualifies. `MiniLM-L12` and `bge-reranker-base` are within 1
of the current model. Of the target questions, v2-m3 recovers q22.

**Result: v2-m3 meets the rule.** Full numbers, with every question's ranks, are in
`docs/eval/reranker_comparison.json`.

| Model | Step hits (of 36) | Held-out AUC | ms per search |
| --- | --- | --- | --- |
| MiniLM-L6 (current) | 28 | 0.779 | 53 |
| MiniLM-L12 | 28 | 0.783 | 102 |
| bge-reranker-base | 27 | 0.787 | 315 |
| bge-reranker-v2-m3 | 30 | 0.829 | 1015 |

- **Gains:** q38 moves its answering step from rank 12 to 3, and q44 from 10 to 3.
  Six more questions move their answering step up to rank 1 (q04, q05, q15, q21,
  q29, q41). q14 improves from 9 to 6, still outside the top 5.
- **Losses:** q19 goes from 2 to 3 and q42 from 1 to 2, both still hits.
- **Prediction:** right that v2-m3 gets the most step hits and qualifies, and that
  the other two stay within 1. Wrong about q22. Its answering step is 29th nearest,
  so it isn't among the 15 any re-ranker sees; the fetch experiment had already
  shown that. q25 and q45 are out of reach for the same reason.
- The current model's AUC matches the 21 Dec run exactly (0.865 and 0.779), so the
  comparison reproduces.

**What this does not decide.** It leaves out the score gates and runs on a laptop.
Switching is its own change, and must still:
- re-set `MIN_CE_SCORE` and `CE_DROP_GAP` on v2-m3's score scale;
- pass the full eval with no verdict worse, the no-answer questions included;
- check the speed on the deploy host, which is likely slower than this laptop.

If any of these fails, the current model stays.

### Can v2-m3 run on a small host? (2026-12-24)

v2-m3 has 567 M parameters to the current model's 22 M. Before retuning anything
for it, `scripts/measure_reranker_host.py` runs inside the project's Docker image,
limited to 1 CPU and 2 GB, the host size chosen for the demo. It loads the text
encoder and one re-ranker, as the API holds them at query time, then times 36
searches of 15 candidates each.

**Rule**, set before the run. v2-m3 goes on to the switch only if, in that
container, it:

1. loads next to the text encoder without being killed for memory;
2. peaks at no more than 1.6 GB, leaving a fifth of the 2 GB for the API and
   requests;
3. takes no more than 1.5 s per search (median).

One CPU of this laptop inside Docker is likely faster than a cloud CPU, so passing
is necessary but not enough. Failing is decisive.

**Result: rejected on rules 2 and 3.** The current re-ranker stays.

| In 1 CPU, 2 GB, 1 thread | MiniLM-L6 (current) | bge-reranker-v2-m3 |
| --- | --- | --- |
| Loads next to the text encoder | yes | yes |
| Peak memory | 1,097 MB | 2,349 MB |
| Median per search (p90) | 336 ms (493 ms) | 11,574 ms (17,740 ms) |

v2-m3 is about 34 times slower than the current model and almost 8 times over the
limit. Its peak is over the container's 2 GB, yet it wasn't killed. That is likely
because the reading counts the memory-mapped model file, which the container can
reclaim, so treat the peak as approximate. It still doesn't leave room for the API.

**Method change, stated plainly.** The first attempt didn't fix the thread count, and
PyTorch started 6 threads, one per core of the machine, inside a 1-CPU container.
The current model took 1,288 ms per search that way. v2-m3 was still running at 1.6
GB after 17 minutes and was stopped. Both were rerun with `OMP_NUM_THREADS=1`, as a
1-CPU host should be set up. The rule itself didn't change.

**What it leaves.** The step-level gain from v2-m3 (above) is real, but it doesn't
fit the host chosen for the demo. It might suit a larger host or a GPU. The first
attempt also showed that the API's thread count should follow the container's CPU
limit: on this host, the current model runs about 4 times faster with 1 thread.

### Keyword search beside vector search (2026-12-24)

Three answering steps are never among the 15 nearest by vector: q22's "Configure
Product Pricing" (rank 29), q25's "Explore Billing, Invoicing…" (44) and q45's
"Checkout Session with Metadata" (34). Postgres full-text search stems "price" and
"pricing" to the same word, and "invoice" and "invoicing", so it might find the
first two.

**Measure** (`scripts/compare_fetch.py`, no Claude calls, no pipeline change). For
each question it fetches candidates three ways: the vector top 15 within
`MAX_DISTANCE`, as now; the full-text top 15 (`to_tsvector('english')`, the
question's words OR-ed, ranked by `ts_rank_cd`); and the union of both. Each set is
re-ranked by the current cross-encoder with its gates and dedup, and the top 5 are
kept. It reports recall@15 for each fetch, step hits after re-ranking, and how
many of the 20 uncovered questions return any step.

**Rule**, set before the run: hybrid fetch goes on to a pipeline change only if the
union gets at least 2 more step hits than vector alone. Otherwise it is rejected,
and the bottleneck is the re-ranker, not the fetch.

**Prediction:** full-text fetches q22's and q25's answering steps but not q45's,
which shares no words with its question. After re-ranking the union gains at most
1 step hit (q22): q25's step scores −6.19, under its keep floor of −3.34. So it is
likely rejected. Uncovered questions that return steps: no more than one extra.

**Result: meets the rule, with a no-answer cost.** Saved in `docs/eval/fetch_comparison.json`.
The vector row matches the full eval without HyDE (25 step hits; 6 uncovered
questions return steps), so the script reproduces the pipeline.

| Fetch | Answering step fetched | Step hits | Held-out step hits | Uncovered returning steps |
| --- | --- | --- | --- | --- |
| Vector (now) | 26/36 | 25/36 | 11/16 | 6/20 |
| Keyword only | 32/36 | 29/36 | 11/16 | 9/20 |
| Union | 32/36 | 28/36 | 11/16 | 9/20 |

- **The union gains q07, q08 and q19** (cancelling or pausing a subscription, and
  SEPA/BACS). That is 3 more step hits, over the rule's 2.
- **It costs no-answer accuracy.** Three uncovered questions now return steps: q26
  (identity documents), q49 (partial refund) and q52 (VAT number on invoices). That
  is 3 more no-answer misses, against a predicted one at most.
- **The prediction was mostly wrong.** q22's step is fetched but again loses the
  re-rank in the union, though keyword alone keeps it. Keyword search didn't reach
  q25's step: common words like "download" and "Stripe" outrank it, because
  `ts_rank_cd` doesn't weight words by rarity. It did fetch q45's step, which shared
  no words in the way predicted, but that step still failed the re-rank. None of the
  three gains were predicted.
- **The held-out questions don't move** (11/16 for all three), so the gains are all
  in q01–q25, the questions the gates were tuned on.

**Decision: not taken to stage 2.** The rule's step-hit bar is met. But stage 2
requires no verdict worse, and three no-answer verdicts would be. All three gains are
on the questions the gates were tuned on, and held-out step hits don't move. Closing
the no-answer gap would mean tuning the gates on these same questions. The vector
fetch stays as it is.

If this is taken up again, the next attempt is true BM25 with rare-word weighting
(for example `bm25s`), with its own prediction, judged on held-out questions, and
ideally after more held-out questions have been written.

## Remaining failure modes

- **Right tutorial, wrong steps.** Without HyDE (2026-12-23), 29 of 36 answerable
  questions get a step from the right tutorial and 25 get a step that answers them
  (19 at rank 1). q14, q19, q22 and q25 get only the right tutorial.
- **HyDE finds the right tutorial more often, but not the answering step.** Four
  HyDE runs on 2026-12-23 scored 27, 28, 28 and 28 of 36 PASS (25 without HyDE) and
  22, 25, 25 and 25 answering steps (25 without). The first run alone suggested HyDE
  loses steps; the next three didn't repeat it. Per question, HyDE is not neutral:
  q21 lost its answering step in all four runs and q07 gained one in three, while
  q05, q08 and q15 changed from run to run.
- **q05 "verify webhook signatures" with HyDE.** The webhooks
  tutorial's step 10, "Construct and Verify the Stripe Event", answers it, but with
  HyDE the three steps fetched were about storing the signing secret, so both
  citation runs answered that the tutorials don't cover verification. The retrieval
  eval still scores q05 PASS, because it scores by tutorial, not by step. Without
  HyDE, step 10 comes back at rank 2; with HyDE it was missing in two of four runs. q05 was one of the chat
  page's example questions; q03 replaced it.
- **Covered steps cut by the distance filter (q07 "cancel", q08 "pause").** The
  webhooks tutorial's step 29 answers both and is fetched, but `MAX_DISTANCE`
  (1.15) drops it before re-ranking: its distance is 1.22 and 1.29 without HyDE.
  Raising the cutoff is not the fix. 1.3 was the best value on q01–q25 (19 to 22
  correct, answerable and no-answer together) but made q26–q56 worse (20 to 18,
  2026-12-21, no HyDE): one more answer, three more uncovered questions given
  steps. The re-ranker can't undo that. It scores those wrong steps −3.8 to −4.3,
  above the correct step for q38 at −6.5.
- **Semantically-adjacent gaps (q17 "add team member").**
  No covering tutorial exists, but retrieval surfaces topically-near steps
  (signing in) that the cross-encoder rates as *positively* relevant (CE +4…+6). No CE floor can reject these without also
  dropping genuinely-covered queries, so no-answer calibration tops out here.
  The unified no-answer synthesis prompt is the second line of defense; the real
  fix is ingesting the missing subscription / refund / team tutorials.
- **Ranking near-ties on multi-tutorial queries (q21, q25).** The expected
  tutorial is retrieved but not at rank 1 (e.g. q21 "integrate into my website"
  ranks the payment-methods tutorial just above the integration tutorial), so
  they score PARTIAL rather than PASS.
- **Mildly-positive bleed.** The CE floor removes strongly-negative foreign
  matches (Claude Code steps at −9…−11) but not mild ones (≈ +2.8). Clean-corpus
  mode removes them entirely; in production the fix is scoping the index, not
  thresholding.
- **Corpus quality.** Several `stripe_corpus.json` topics were never ingested
  (`subscriptions`, `refunds`, `team_management`), and one `account_setup`
  video (`ArD4oZDtL_0`) teaches evading Stripe's fraud checks, not legitimate
  setup. It is no longer in `stripe_corpus.json` or the eval corpus, and should be
  deleted from any index that has it.
